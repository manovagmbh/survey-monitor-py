"""Durable mail snapshots and atomic approval batches shared by cron and UI."""

from contextlib import closing, contextmanager
from dataclasses import asdict
from datetime import date, datetime, timezone as utc_timezone
import hmac
import json
from pathlib import Path
import secrets
import sqlite3
from uuid import uuid4

from .analysis import comparison_rows, count_changes, data_warnings
from .models import Contact, PreparedMail, is_survey_report
from .periods import Periods, Window
from .rendering import MAIL_TEMPLATE_VERSION, render_email


class ReviewConflict(ValueError):
    pass


def unpack_mail(payload: dict, *, refresh_template: bool = True) -> PreparedMail:
    contact = dict(payload["contact"])
    contact["emails"] = tuple(contact["emails"])
    contact["member_unit_ids"] = tuple(contact.get("member_unit_ids", []))
    report = payload["report"]
    subject, html, plain = payload["subject"], payload["html"], payload["plain"]
    survey_report = is_survey_report(report)
    legacy_report = survey_report and ("changes" not in report or "means" in report)
    if legacy_report:
        # Older snapshots can supply period totals but may predate season data.
        stats = {key: {"count": summary["count"], "source": summary["source"]} for key, summary in report["stats"].items()}
        report = {
            **report,
            "mail_name": contact["name"] or "Ihr Betrieb",
            "stats": stats,
            "changes": count_changes(stats),
            "distributions": {"source": comparison_rows(stats)},
            "warnings": data_warnings(stats),
        }
        for key in ("weighted", "mean_change_percent", "country_change_pp", "min_responses", "min_country_count", "means", "mean_findings", "country_findings"):
            report.pop(key, None)
    if survey_report and refresh_template and (legacy_report or payload.get("template_version", 0) < MAIL_TEMPLATE_VERSION):
        subject, html, plain = render_email(report)
    return PreparedMail(Contact(**contact), report, subject, html, plain, Path(payload["path"]))


def unpack_periods(context: dict) -> Periods:
    windows = {key: Window(date.fromisoformat(value["start"]), date.fromisoformat(value["stop"])) for key, value in context["periods"].items()}
    return Periods(windows["current"], windows["previous"], windows["year"], context["kind"], context["year_alignment"])


class ReviewQueue:
    def __init__(self, path: Path):
        self.path = path.resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as conn, conn:
            conn.execute("CREATE TABLE IF NOT EXISTS review_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            conn.execute("INSERT OR IGNORE INTO review_meta VALUES ('instance_id', ?)", (uuid4().hex,))
            conn.execute("CREATE TABLE IF NOT EXISTS review_batches (id TEXT PRIMARY KEY, created_at TEXT NOT NULL, status TEXT NOT NULL, token TEXT NOT NULL, context TEXT NOT NULL, result TEXT)")
            conn.execute("CREATE TABLE IF NOT EXISTS review_items (id TEXT PRIMARY KEY, batch_id TEXT NOT NULL REFERENCES review_batches(id), payload TEXT NOT NULL, selected INTEGER NOT NULL DEFAULT 0)")
            conn.execute("CREATE INDEX IF NOT EXISTS review_items_batch ON review_items(batch_id)")

    @contextmanager
    def connection(self):
        with closing(sqlite3.connect(self.path, timeout=30)) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            yield conn

    @property
    def instance_id(self) -> str:
        with self.connection() as conn:
            return conn.execute("SELECT value FROM review_meta WHERE key='instance_id'").fetchone()[0]

    def enqueue(self, mails: list[PreparedMail], periods: Periods, *, output: Path, timezone: str, state_path: Path, log_dir: Path, resend: bool = False, demo: bool = False, recipients_path: Path | None = None, virtual_units_path: Path | None = None) -> str:
        identifier = uuid4().hex
        context = {"periods": {key: {"start": window.start.isoformat(), "stop": window.stop.isoformat()} for key, window in periods.items()}, "kind": periods.kind, "year_alignment": periods.year_alignment, "output": str(output.resolve()), "timezone": timezone, "state_path": str(state_path.resolve()), "log_dir": str(log_dir.resolve()), "resend": resend, "demo": demo}
        context["recipient_paths"] = {key: str(value.resolve()) for key, value in (("recipients", recipients_path), ("virtual_units", virtual_units_path)) if value is not None}
        rows = []
        for mail in mails:
            payload = {"contact": asdict(mail.contact), "report": mail.report, "subject": mail.subject, "html": mail.html, "plain": mail.plain, "path": str(mail.path.resolve()), "template_version": MAIL_TEMPLATE_VERSION}
            rows.append((uuid4().hex, identifier, json.dumps(payload, ensure_ascii=False, allow_nan=False)))
        with self.connection() as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            # A cron refresh replaces unapproved lists; already approved sends
            # keep their immutable snapshot. Superseded lists remain in history.
            conn.execute("UPDATE review_batches SET status='superseded' WHERE status='pending'")
            conn.execute("INSERT INTO review_batches VALUES (?, ?, 'pending', ?, ?, NULL)", (identifier, datetime.now(utc_timezone.utc).isoformat(), secrets.token_urlsafe(32), json.dumps(context)))
            conn.executemany("INSERT INTO review_items (id, batch_id, payload) VALUES (?, ?, ?)", rows)
        return identifier

    def get(self, identifier: str) -> dict | None:
        with self.connection() as conn:
            row = conn.execute("SELECT * FROM review_batches WHERE id=?", (identifier,)).fetchone()
            if row is None:
                return None
            batch = dict(row)
            batch["context"] = json.loads(batch["context"])
            batch["result"] = json.loads(batch["result"]) if batch["result"] else None
            refresh_template = batch["status"] in {"pending", "processing"}
            batch["items"] = [
                {"id": item["id"], "mail": unpack_mail(json.loads(item["payload"]), refresh_template=refresh_template), "selected": bool(item["selected"])}
                for item in conn.execute("SELECT * FROM review_items WHERE batch_id=? ORDER BY rowid", (identifier,))
            ]
            return batch

    def latest(self) -> dict | None:
        with self.connection() as conn:
            row = conn.execute("SELECT id FROM review_batches ORDER BY created_at DESC, rowid DESC LIMIT 1").fetchone()
        return self.get(row[0]) if row else None

    def claim(self, identifier: str, token: str, selected: list[str], *, email_updates: dict[str, tuple[str, ...]] | None = None, persist=None, approve: bool = True) -> dict:
        with self.connection() as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT status, token FROM review_batches WHERE id=?", (identifier,)).fetchone()
            if row is None or row["status"] != "pending" or not hmac.compare_digest(row["token"].encode(), token.encode()):
                raise ReviewConflict("Die Freigabeliste ist nicht mehr aktuell oder wurde bereits bearbeitet.")
            known = {item[0] for item in conn.execute("SELECT id FROM review_items WHERE batch_id=?", (identifier,))}
            if not set(selected).issubset(known):
                raise ReviewConflict("Die Auswahl enthält Einträge aus einer anderen Freigabeliste.")
            updates = email_updates or {}
            if not set(updates).issubset(known):
                raise ReviewConflict("Ungültiger Eintrag bei der Adressänderung.")
            # Keep the batch lock while persisting addresses: a stale form must
            # never update CSV/JSON after another reviewer has claimed the batch.
            if persist is not None:
                persist()
            for item_id, emails in updates.items():
                payload = json.loads(conn.execute("SELECT payload FROM review_items WHERE id=? AND batch_id=?", (item_id, identifier)).fetchone()[0])
                payload["contact"]["emails"] = list(emails)
                conn.execute("UPDATE review_items SET payload=? WHERE id=? AND batch_id=?", (json.dumps(payload, ensure_ascii=False, allow_nan=False), item_id, identifier))
            if approve:
                conn.execute("UPDATE review_batches SET status='processing' WHERE id=?", (identifier,))
                conn.executemany("UPDATE review_items SET selected=1 WHERE batch_id=? AND id=?", ((identifier, value) for value in set(selected)))
            elif updates:
                # Saved addresses are not an approval; future sending still
                # requires a fresh form submission after configuration is fixed.
                conn.execute("UPDATE review_batches SET token=? WHERE id=?", (secrets.token_urlsafe(32), identifier))
        return self.get(identifier)

    def finish(self, identifier: str, result: dict):
        with self.connection() as conn, conn:
            conn.execute("UPDATE review_batches SET status='complete', result=? WHERE id=? AND status='processing'", (json.dumps(result, ensure_ascii=False), identifier))
