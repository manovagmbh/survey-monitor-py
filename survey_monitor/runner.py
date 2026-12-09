"""Prepare every requested report before reaching the email delivery boundary."""

from collections import deque
import json
import logging
from pathlib import Path
from time import monotonic, sleep

from .mailer import DeliveryLedger, SESSettings, delivery_failure, make_message, report_key, send_message
from .models import Contact, PreparedMail, is_survey_report
from .periods import Periods
from .pipelines import PipelineContext, get_pipeline
from .run_logging import RunAudit

LOGGER = logging.getLogger(__name__)
RETRY_DELAYS = (2, 4)


def run(
    contacts: list[Contact], periods: Periods, mappings: dict, *,
    output: Path, timezone: str,
    dry_run: bool = True, demo: bool = False,
    db_connection: str = "zeitauswahl", query_timeout: int = 120,
    state_path: Path = Path("output/state/deliveries.sqlite3"),
    resend: bool = False,
    ses_config: dict | None = None,
    log_dir: Path | None = None,
    manual_check_ui: bool = False,
    review_queue_path: Path | None = None,
    recipients_path: Path | None = None,
    virtual_units_path: Path | None = None,
) -> int:
    if dry_run and manual_check_ui:
        raise ValueError("Choose dry-run or manual-check-ui.")
    with RunAudit(contacts, periods, output=output, timezone=timezone, dry_run=dry_run, log_dir=log_dir, mode="MANUAL_REVIEW" if manual_check_ui else None) as audit:
        result = _run(contacts, periods, mappings, output=output, timezone=timezone, dry_run=dry_run, demo=demo, db_connection=db_connection, query_timeout=query_timeout, state_path=state_path, resend=resend, ses_config=ses_config, audit=audit, manual_check_ui=manual_check_ui, review_queue_path=review_queue_path, recipients_path=recipients_path, virtual_units_path=virtual_units_path)
        audit.exit_code = result
        return result


def _run(
    contacts: list[Contact], periods: Periods, mappings: dict, *,
    output: Path, timezone: str,
    dry_run: bool, demo: bool, db_connection: str, query_timeout: int,
    state_path: Path, resend: bool, ses_config: dict | None, audit: RunAudit,
    manual_check_ui: bool, review_queue_path: Path | None,
    recipients_path: Path | None, virtual_units_path: Path | None,
) -> int:
    if demo and not (dry_run or manual_check_ui):
        raise ValueError("Demo data can only be used in dry-run mode.")
    if not contacts:
        raise ValueError("No enabled recipients or unit IDs selected.")
    by_pipeline = {}
    for contact in contacts:
        by_pipeline.setdefault(contact.pipeline, []).append(contact)
    prepared = []
    for pipeline, selected in sorted(by_pipeline.items()):
        module = get_pipeline(pipeline)
        context = PipelineContext(pipeline, selected, periods, mappings.get(pipeline, {}), timezone, db_connection, query_timeout, demo)
        LOGGER.info("Preparing %s: %s unit(s), %s", pipeline.upper(), len(selected), periods.current.label)
        remaining = {contact.unit_id: contact for contact in selected}
        drafts = module.prepare_reminder(module.fetch_rows(context), context)
        for draft in drafts:
            contact = draft.contact
            if remaining.pop(contact.unit_id, None) != contact:
                raise ValueError(f"{pipeline}: received an unexpected or duplicate draft for unit {contact.unit_id}.")
            if not isinstance(draft.report.get("send_eligible"), bool):
                raise ValueError(f"{pipeline}: draft for unit {contact.unit_id} needs a boolean send_eligible value.")
            current = periods.current
            report = {
                "report_type": "reminder",
                "name": contact.name or f"Betrieb {contact.unit_id}",
                **draft.report,
                "pipeline": pipeline,
                "unit_id": contact.unit_id,
                "periods": {**draft.report.get("periods", {}), "current": {
                    "start": current.start.isoformat(), "end": current.end.isoformat(), "label": current.label,
                }},
                "demo": demo,
            }
            stem = f"{contact.unit_id}_{periods.current.start}_{periods.current.end}"
            mail_dir, report_dir = output / "mails" / pipeline, output / "reports" / pipeline
            mail_dir.mkdir(parents=True, exist_ok=True)
            report_dir.mkdir(parents=True, exist_ok=True)
            path = mail_dir / f"{stem}.html"
            path.write_text(draft.html, encoding="utf-8")
            (mail_dir / f"{stem}.txt").write_text(draft.plain, encoding="utf-8")
            (report_dir / f"{stem}.json").write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
            prepared.append(PreparedMail(contact, report, draft.subject, draft.html, draft.plain, path))
            audit.prepared(contact, report, path)
            if is_survey_report(report):
                LOGGER.info("Saved %s (%s current responses)", path, report["stats"]["current"]["count"])
                if not report["send_eligible"]:
                    audit.outcome(contact, "SKIPPED_NO_DATA", "Keine Antworten im Berichtszeitraum oder Vorjahreszeitraum; keine E-Mail.")
                    LOGGER.info("%s/%s: current and year comparison periods are empty; automatic delivery would be skipped.", pipeline, contact.unit_id)
            else:
                LOGGER.info("Saved %s", path)
                if not report["send_eligible"]:
                    audit.outcome(contact, "SKIPPED_INELIGIBLE", report.get("skip_reason") or "Versandbedingung nicht erfüllt.")
        if remaining:
            raise ValueError(f"{pipeline}: expected a draft for every selected contact, including skipped reports.")
    if manual_check_ui:
        from .review_queue import ReviewQueue

        queue = ReviewQueue(review_queue_path or output / "state/review_queue.sqlite3")
        batch_id = queue.enqueue(prepared, periods, output=output, timezone=timezone, state_path=state_path, log_dir=audit.log_path.parent, resend=resend, demo=demo, recipients_path=recipients_path, virtual_units_path=virtual_units_path)
        for mail in prepared:
            audit.outcome(mail.contact, "QUEUED_MANUAL_REVIEW", f"Wartet auf manuelle Freigabe in Stapel {batch_id}; keine E-Mail versendet.")
        LOGGER.info("Manual review batch %s queued with %s row(s), including empty-data rows. No SES client was initialized.", batch_id, len(prepared))
        return 0
    eligible = [mail for mail in prepared if mail.report["send_eligible"]]
    if dry_run:
        missing_recipients = any(not mail.contact.emails for mail in eligible)
        for mail in eligible:
            status = DeliveryLedger.read_status(state_path, report_key(mail.report))
            if status == "sent" and not resend:
                audit.outcome(mail.contact, "SKIPPED_ALREADY_SENT", "Bericht laut Versandprotokoll bereits versendet; im Dry Run keine erneute E-Mail vorgesehen.")
            elif DeliveryLedger.blocks(status, resend=resend):
                audit.outcome(mail.contact, "DRY_RUN_BLOCKED_PREVIOUS_DELIVERY", f"Vorheriger Versandstatus {status}; manuelle Pruefung erforderlich.")
            elif not mail.contact.emails:
                audit.outcome(mail.contact, "DRY_RUN_MISSING_RECIPIENT", "Vorschau erstellt, aber keine Empfaengeradresse konfiguriert.")
            elif missing_recipients:
                audit.outcome(mail.contact, "DRY_RUN_BLOCKED_CONFIGURATION", "Versandlauf wuerde wegen fehlender Empfaengeradressen anderer Berichte abgebrochen.")
            else:
                audit.outcome(mail.contact, "DRY_RUN_WOULD_SEND", "Wuerde versendet: Daten und Empfaenger vorhanden, Versandprotokoll frei. Amazon SES nicht geprueft.")
        LOGGER.info("Dry run complete: %s preview(s) saved, %s eligible for delivery; Amazon SES was not initialized.", len(prepared), len(eligible))
        return 0
    return send_prepared(prepared, audit=audit, state_path=state_path, ses_config=ses_config, resend=resend)


def send_prepared(prepared: list[PreparedMail], *, audit: RunAudit, state_path: Path, ses_config: dict | None, resend: bool = False, force_no_data: bool = False, settings: SESSettings | None = None) -> int:
    eligible = [mail for mail in prepared if mail.report["send_eligible"] or (force_no_data and is_survey_report(mail.report))]
    if not eligible:
        LOGGER.info("No eligible reports; no Amazon SES connection or delivery ledger was created.")
        return 0
    if any(not mail.contact.emails for mail in eligible):
        for mail in eligible:
            audit.outcome(mail.contact, "NOT_SENT_MISSING_RECIPIENT" if not mail.contact.emails else "NOT_SENT_CONFIGURATION", "Versandlauf vor Amazon SES abgebrochen: Mindestens eine Empfaengeradresse fehlt.")
        raise ValueError("Every eligible unit needs an email address before --send.")
    try:
        settings = settings or (SESSettings.from_config(ses_config) if ses_config is not None else SESSettings.from_config())
    except ValueError:
        for mail in eligible:
            audit.outcome(mail.contact, "NOT_SENT_CONFIGURATION", "Keine E-Mail: Amazon SES-Konfiguration fehlt oder ist ungueltig.")
        raise
    ledger = DeliveryLedger(state_path)
    failures = 0
    pending = deque((mail, 0, 0.0, None) for mail in eligible)
    while pending:
        mail, attempt, retry_at, previous_status = pending.popleft()
        if attempt and (delay := retry_at - monotonic()) > 0:
            sleep(delay)
        key = report_key(mail.report)
        message = make_message(mail.contact, mail.subject, mail.html, mail.plain, settings)
        if not attempt:
            claimed, previous_status = ledger.claim_with_status(key, resend=resend)
            if not claimed:
                audit.outcome(mail.contact, "SKIPPED_ALREADY_SENT" if previous_status == "sent" else "BLOCKED_PREVIOUS_DELIVERY", f"Versandprotokoll: {previous_status}; in diesem Lauf keine erneute E-Mail versendet.")
                LOGGER.warning("Skipped %s (delivery status: %s).", key, previous_status)
                if previous_status != "sent":
                    failures += 1
                continue
        try:
            message_id = send_message(message, mail.contact, settings, wait_for_slot=ledger.wait_for_send_slot)
        except Exception as exc:
            status, retry = delivery_failure(exc)
            error = type(exc).__name__
            if retry and attempt < len(RETRY_DELAYS):
                pending.append((mail, attempt + 1, monotonic() + RETRY_DELAYS[attempt], previous_status))
                LOGGER.warning("Amazon SES send attempt for %s failed (%s); queued for retry.", key, error)
                continue
            if status == "retryable":
                ledger.finish(key, previous_status if previous_status in {"sent", "uncertain"} else status)
                audit.outcome(mail.contact, "FAILED_RETRYABLE", f"Amazon SES-Fehler ({error}); dieser Versuch kann nach Behebung der Ursache wiederholt werden.")
                LOGGER.error("Delivery failed for %s (%s); this attempt can be retried.", key, error)
            else:
                ledger.finish(key, status)
                audit.outcome(mail.contact, "FAILED_UNCERTAIN", f"Amazon SES-Fehler ({error}); Zustellung unklar, SES-Ereignisse vor Wiederholung pruefen.")
                LOGGER.error("Delivery uncertain for %s (%s); inspect SES events before using --resend.", key, error)
            failures += 1
        else:
            provider_id = message_id if isinstance(message_id, str) else None
            override = " Manuelle Freigabe trotz fehlender Antworten." if force_no_data and not mail.report["send_eligible"] else ""
            audit.outcome(mail.contact, "SENT", f"E-Mail von Amazon SES angenommen; MessageId={provider_id or 'nicht verfuegbar'}.{override}", message_id=provider_id)
            ledger.finish(key, "sent")
            LOGGER.info("Sent %s", key)
    return 1 if failures else 0
