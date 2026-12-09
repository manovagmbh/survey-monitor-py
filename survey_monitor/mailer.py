"""Amazon SES API delivery and a persistent guard against duplicate scheduled mail."""

from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.message import EmailMessage
from email import policy
from email.headerregistry import Address
from email.utils import formatdate, make_msgid
import os
from pathlib import Path
import sqlite3
from time import sleep, time_ns

from .config import validate_address
from .branding import LOGO_CID, SUPPORT_EMAIL, logo_bytes, logo_data_uri
from .models import Contact
from .ledger_migrations import migrate_delivery_keys, recorded_status


SES_SEND_INTERVAL_NS = 200_000_000  # Five sends per second.


@dataclass(frozen=True)
class SESSettings:
    region: str
    sender: str
    sender_name: str = "MANOVA"
    reply_to: str = SUPPORT_EMAIL
    configuration_set: str = ""
    profile_name: str = ""
    aws_access_key_id: str = field(default="", repr=False)
    aws_secret_access_key: str = field(default="", repr=False)
    aws_session_token: str = field(default="", repr=False)
    timeout: int = 30

    @classmethod
    def from_config(cls, config: dict | None = None):
        config = config or {}
        region = config.get("region", "").strip() or os.getenv("AWS_REGION", "") or os.getenv("AWS_DEFAULT_REGION", "")
        sender = config.get("sender", "").strip()
        if not region or not sender:
            raise ValueError("Email delivery requires ses.region and ses.sender in config/settings.toml.")
        access = config.get("aws_access_key_id", "").strip()
        secret = config.get("aws_secret_access_key", "").strip()
        if secret == "AMAZON_SES_KEY":
            secret = os.getenv("AMAZON_SES_KEY", "").strip()
            if not secret:
                raise ValueError("ses.aws_secret_access_key references AMAZON_SES_KEY, but it is not set in the environment or .env file.")
        token = config.get("aws_session_token", "").strip()
        if bool(access) != bool(secret) or (token and not access):
            raise ValueError("Set both ses.aws_access_key_id and ses.aws_secret_access_key; a session token requires both.")
        profile = config.get("profile_name", "").strip()
        if profile and access:
            raise ValueError("Use either SES credentials in the config or ses.profile_name.")
        sender_name = config.get("sender_name", "MANOVA").strip()
        if any(character in sender_name for character in "\r\n"):
            raise ValueError("ses.sender_name must not contain line breaks.")
        reply_to = config.get("reply_to", "").strip() or SUPPORT_EMAIL
        timeout = int(config.get("timeout_seconds", 30))
        if timeout < 1:
            raise ValueError("ses.timeout_seconds must be positive.")
        return cls(region, validate_address(sender), sender_name, validate_address(reply_to), config.get("configuration_set", "").strip(), profile, access, secret, token, timeout)


def create_ses_client(settings: SESSettings):
    # Import and credential resolution occur only in the actual delivery phase.
    import boto3
    from botocore.config import Config

    options = {"region_name": settings.region}
    if settings.profile_name:
        options["profile_name"] = settings.profile_name
    if settings.aws_access_key_id:
        options["aws_access_key_id"] = settings.aws_access_key_id
        options["aws_secret_access_key"] = settings.aws_secret_access_key
        if settings.aws_session_token:
            options["aws_session_token"] = settings.aws_session_token
    session = boto3.Session(**options)
    # SES has no send idempotency key. Avoid automatic SDK resend after a timeout.
    return session.client("sesv2", config=Config(connect_timeout=settings.timeout, read_timeout=settings.timeout, retries={"mode": "standard", "total_max_attempts": 1}))


def make_message(contact: Contact, subject: str, html: str, plain: str, settings: SESSettings) -> EmailMessage:
    message = EmailMessage()
    message["From"] = str(Address(display_name=settings.sender_name, addr_spec=settings.sender))
    message["To"] = ", ".join(contact.emails)
    # Prevent any CSV-supplied line breaks from creating additional headers.
    message["Subject"] = " ".join(subject.splitlines())
    message["Date"] = formatdate(localtime=False, usegmt=True)
    message["Message-ID"] = make_msgid()
    if settings.reply_to:
        message["Reply-To"] = settings.reply_to
    message.set_content(plain, cte="quoted-printable")
    # Dry-run HTML is self-contained. Email clients receive the same logo as a
    # MIME-related inline image, without loading a website or a local file path.
    embedded_logo = logo_data_uri()
    has_logo = embedded_logo in html
    message.add_alternative(html.replace(embedded_logo, f"cid:{LOGO_CID}") if has_logo else html, subtype="html", cte="quoted-printable")
    if has_logo:
        message.get_payload()[-1].add_related(
            logo_bytes(), maintype="image", subtype="png", cid=f"<{LOGO_CID}>",
            disposition="inline", filename="manova-logo.png",
        )
    return message


def send_message(message: EmailMessage, contact: Contact, settings: SESSettings, *, wait_for_slot: Callable[[int], None] | None = None) -> str:
    request = {
        "FromEmailAddress": settings.sender,
        "Destination": {"ToAddresses": list(contact.emails)},
        "Content": {"Raw": {"Data": message.as_bytes(policy=policy.SMTP)}},
    }
    if settings.configuration_set:
        request["ConfigurationSetName"] = settings.configuration_set
    with closing(create_ses_client(settings)) as client:
        if wait_for_slot is not None:
            wait_for_slot(len(contact.emails))
        response = client.send_email(**request)
    message_id = response.get("MessageId")
    if not isinstance(message_id, str) or not message_id:
        raise RuntimeError("Amazon SES returned no message ID; delivery is uncertain.")
    return message_id


def delivery_failure(exc: Exception) -> tuple[str, bool]:
    """Return the ledger status and whether the send is safe to retry now."""
    from botocore.exceptions import ClientError, ConnectTimeoutError, EndpointConnectionError, NoCredentialsError, PartialCredentialsError, ParamValidationError

    if isinstance(exc, (ConnectTimeoutError, EndpointConnectionError)):
        return "retryable", True
    if isinstance(exc, (NoCredentialsError, PartialCredentialsError, ParamValidationError)):
        return "retryable", False
    if isinstance(exc, ClientError):
        code = exc.response.get("Error", {}).get("Code")
        status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0)
        if status == 429 or code in {"Throttling", "ThrottlingException", "TooManyRequestsException"}:
            return "retryable", True
        if 400 <= status < 500 and status != 408 and code not in {"RequestTimeout", "RequestTimeoutException"}:
            return "retryable", False
    return "uncertain", False


class DeliveryLedger:
    """Claim before SES; interrupted or ambiguous attempts require explicit review.

    SES cannot guarantee exactly-once delivery. Keeping uncertain claims avoids
    duplicating messages when the server accepted one just before a disconnect.
    """

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute("CREATE TABLE IF NOT EXISTS deliveries (report_key TEXT PRIMARY KEY, status TEXT NOT NULL, updated_at TEXT NOT NULL)")
            conn.execute("CREATE TABLE IF NOT EXISTS ses_send_rate (id INTEGER PRIMARY KEY CHECK (id = 1), next_slot_ns INTEGER NOT NULL)")
            migrate_delivery_keys(conn)

    @staticmethod
    def blocks(status: str | None, *, resend: bool) -> bool:
        return status not in {None, "retryable"} and (not resend or status == "sending")

    def claim(self, key: str, *, resend: bool = False) -> bool:
        claimed, _ = self.claim_with_status(key, resend=resend)
        return claimed

    def claim_with_status(self, key: str, *, resend: bool) -> tuple[bool, str | None]:
        now = datetime.now(timezone.utc).isoformat()
        with closing(sqlite3.connect(self.path, timeout=30)) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            status = recorded_status(conn, key)
            if self.blocks(status, resend=resend):
                return False, status
            conn.execute("INSERT INTO deliveries VALUES (?, 'sending', ?) ON CONFLICT(report_key) DO UPDATE SET status='sending', updated_at=excluded.updated_at", (key, now))
            return True, status

    def wait_for_send_slot(self, recipient_count: int):
        # Direct sends and UI approvals using this ledger share the same rate.
        # Each recipient consumes a slot because SES counts recipients in its quota.
        interval = SES_SEND_INTERVAL_NS * max(1, recipient_count)
        with closing(sqlite3.connect(self.path, timeout=30)) as conn:
            while True:
                with conn:
                    conn.execute("BEGIN IMMEDIATE")
                    row = conn.execute("SELECT next_slot_ns FROM ses_send_rate WHERE id = 1").fetchone()
                    now = time_ns()
                    if row is None or row[0] <= now:
                        conn.execute("INSERT INTO ses_send_rate VALUES (1, ?) ON CONFLICT(id) DO UPDATE SET next_slot_ns=excluded.next_slot_ns", (now + interval,))
                        return
                sleep((row[0] - now) / 1_000_000_000)

    def finish(self, key: str, status: str):
        if status not in {"sent", "uncertain", "retryable"}:
            raise ValueError("Invalid delivery status.")
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute("UPDATE deliveries SET status=?, updated_at=? WHERE report_key=?", (status, datetime.now(timezone.utc).isoformat(), key))

    def status(self, key: str) -> str | None:
        with closing(sqlite3.connect(self.path)) as conn:
            return recorded_status(conn, key)

    @staticmethod
    def read_status(path: Path, key: str) -> str | None:
        """Check an existing ledger without creating or modifying it in a dry run."""
        if not path.exists():
            return None
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
            return recorded_status(conn, key)


def report_key(report: dict) -> str:
    period = report["periods"]["current"]
    return f"{report['pipeline']}:{report['unit_id']}:{period['start']}:{period['end']}"
