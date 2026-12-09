"""Shared preparation for pipelines that send a survey overview."""

from collections import defaultdict
import logging

from ..analysis import build_report
from ..database import fetch_responses
from ..demo import demo_responses
from ..models import Contact, MailDraft, Response
from ..rendering import render_email
from . import PipelineContext

LOGGER = logging.getLogger("survey_monitor.runner")


def fetch_rows(context: PipelineContext) -> list[Response]:
    if context.demo:
        return demo_responses(context.pipeline, context.contacts, context.periods)
    source_ids = context.source_ids
    LOGGER.info("Fetching one %s batch for all %s source unit(s), covering reporting and season comparison windows.", context.pipeline.upper(), len(source_ids))
    return fetch_responses(
        context.pipeline, source_ids, context.periods, timezone=context.timezone,
        connection=context.db_connection, timeout=context.query_timeout,
    )


def process_rows(rows: list[Response], contact: Contact, context: PipelineContext) -> dict:
    report = build_report(contact, rows, context.periods, context.mappings)
    report["report_type"] = "survey"
    report["demo"] = context.demo
    report["send_eligible"] = report["stats"]["current"]["count"] > 0 or report["stats"]["year"]["count"] > 0
    report["skip_reason"] = "" if report["send_eligible"] else "No responses in the current or year comparison period."
    return report


def build_email(report: dict) -> tuple[str, str, str]:
    return render_email(report)


def prepare_survey(rows: list[Response], context: PipelineContext, *, process_rows, build_email):
    LOGGER.info("Loaded %s %s response(s); grouping by unit ID in Python.", len(rows), context.pipeline.upper())
    by_unit = defaultdict(list)
    for row in rows:
        by_unit[row.unit_id].append(row)
    for contact in context.contacts:
        selected = [row for unit_id in contact.source_unit_ids for row in by_unit[unit_id]]
        report = process_rows(selected, contact, context)
        yield MailDraft(contact, report, *build_email(report))
