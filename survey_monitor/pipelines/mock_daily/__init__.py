"""Unregistered reminder example. Copy this layout for any schedule."""

from collections import Counter
from datetime import date
from html import escape

from ...database import execute_query, load_query
from ...models import MailDraft
from .. import PipelineContext

DEMO_CONTACT = (101, "Demo Survey Team")


def fetch_rows(context: PipelineContext):
    """Fetch one batch for all contacts, with synthetic rows in demo mode."""
    if context.demo:
        return [{"unit_id": unit_id, "pending_count": 2} for unit_id in context.source_ids]
    window = context.periods.current
    return execute_query(
        context.pipeline, load_query(__name__),
        {"unit_ids": context.source_ids, "current_start": window.start, "current_stop": window.stop},
        timezone=context.timezone, connection=context.db_connection, timeout=context.query_timeout,
    )


def process_rows(rows) -> Counter[int]:
    """Count pending items for each source unit."""
    pending = Counter()
    for row in rows:
        pending[row["unit_id"]] += row["pending_count"]
    return pending


def build_email(pending_count: int, period_end: date) -> tuple[str, str, str]:
    subject = f"Survey reminder | {period_end:%d.%m.%Y}"
    plain = f"Please review your pending survey items. Open items: {pending_count}." if pending_count else "You have no open survey items."
    html = f"<h1>{escape(subject)}</h1><p>{escape(plain)}</p>"
    return subject, html, plain


def prepare_reminder(rows, context: PipelineContext):
    pending = process_rows(rows)
    for contact in context.contacts:
        pending_count = sum(pending[unit_id] for unit_id in contact.source_unit_ids)
        report = {
            "pending_count": pending_count,
            "send_eligible": pending_count > 0,
            "skip_reason": "" if pending_count > 0 else "Keine offenen Befragungsaufgaben.",
        }
        yield MailDraft(contact, report, *build_email(pending_count, context.periods.current.end))
