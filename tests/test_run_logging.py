from dataclasses import replace
import json
import logging
from unittest.mock import MagicMock

import pytest

from survey_monitor.database import DataError
from survey_monitor.mailer import DeliveryLedger, SESSettings
from survey_monitor.runner import run


def summaries(directory):
    return [json.loads(path.read_text(encoding="utf-8")) for path in sorted(directory.glob("*.json"))]


def test_dry_run_logs_ready_and_empty_resorts_to_console_and_file(tmp_path, monkeypatch, caplog, contact, periods, mappings, response_factory):
    first = replace(contact, name="Test Resort")
    second = replace(contact, unit_id=999, name="Empty Resort")
    monkeypatch.setattr("survey_monitor.pipelines.survey.fetch_responses", MagicMock(return_value=[response_factory()]))
    ses = MagicMock(side_effect=AssertionError("SES accessed"))
    monkeypatch.setattr("survey_monitor.runner.SESSettings.from_config", ses)
    with caplog.at_level(logging.INFO):
        assert run([first, second], periods, mappings, output=tmp_path, timezone="Europe/Vienna", state_path=tmp_path / "state/ledger.sqlite3") == 0
    summary = summaries(tmp_path / "logs")[0]
    assert summary["mode"] == "DRY_RUN"
    assert summary["exit_code"] == 0
    assert summary["counts"] == {"DRY_RUN_WOULD_SEND": 1, "SKIPPED_NO_DATA": 1}
    assert summary["results"][0]["name"] == "Test Resort"
    assert summary["results"][0]["current_count"] == 1
    text = next((tmp_path / "logs").glob("*.log")).read_text(encoding="utf-8")
    for content in ("VERSANDUEBERSICHT", "ERGEBNIS | DRY_RUN_WOULD_SEND", "ERGEBNIS | SKIPPED_NO_DATA", "Test Resort", "Empty Resort"):
        assert content in caplog.text and content in text
    assert not ses.called
    assert not (tmp_path / "state").exists()


def test_dry_run_explains_missing_recipients_and_blocked_batch(tmp_path, monkeypatch, contact, periods, mappings, response_factory):
    second = replace(contact, unit_id=999, emails=())
    rows = [response_factory(), response_factory(2, unit_id=999)]
    monkeypatch.setattr("survey_monitor.pipelines.survey.fetch_responses", MagicMock(return_value=rows))
    assert run([contact, second], periods, mappings, output=tmp_path, timezone="Europe/Vienna", state_path=tmp_path / "ledger.sqlite3") == 0
    entries = summaries(tmp_path / "logs")[0]["results"]
    assert entries[0]["status"] == "DRY_RUN_BLOCKED_CONFIGURATION"
    assert entries[1]["status"] == "DRY_RUN_MISSING_RECIPIENT"
    assert all(entry["reason"] for entry in entries)


@pytest.mark.parametrize("status,expected", [("sent", "SKIPPED_ALREADY_SENT"), ("sending", "DRY_RUN_BLOCKED_PREVIOUS_DELIVERY"), ("uncertain", "DRY_RUN_BLOCKED_PREVIOUS_DELIVERY")])
def test_dry_run_reads_delivery_status_without_mutating_ledger(tmp_path, monkeypatch, contact, periods, mappings, response_factory, status, expected):
    path = tmp_path / "ledger.sqlite3"
    ledger = DeliveryLedger(path)
    key = f"{contact.pipeline}:{contact.unit_id}:{periods.current.start}:{periods.current.end}"
    assert ledger.claim(key)
    if status != "sending":
        ledger.finish(key, status)
    before, modified = path.read_bytes(), path.stat().st_mtime_ns
    monkeypatch.setattr("survey_monitor.pipelines.survey.fetch_responses", MagicMock(return_value=[response_factory()]))
    assert run([contact], periods, mappings, output=tmp_path, timezone="Europe/Vienna", state_path=path) == 0
    assert summaries(tmp_path / "logs")[0]["results"][0]["status"] == expected
    assert path.read_bytes() == before and path.stat().st_mtime_ns == modified


def test_send_summary_distinguishes_success_failure_and_no_data(tmp_path, monkeypatch, contact, periods, mappings, response_factory):
    contacts = [contact, replace(contact, unit_id=999), replace(contact, unit_id=888)]
    rows = [response_factory(), response_factory(2, unit_id=999)]
    monkeypatch.setattr("survey_monitor.pipelines.survey.fetch_responses", MagicMock(return_value=rows))
    monkeypatch.setattr("survey_monitor.runner.SESSettings.from_config", lambda: SESSettings("eu-central-1", "sender@example.com"))
    sender = MagicMock(side_effect=["ses-accepted-123", OSError("disconnected")])
    monkeypatch.setattr("survey_monitor.runner.send_message", sender)
    assert run(contacts, periods, mappings, output=tmp_path, timezone="Europe/Vienna", state_path=tmp_path / "ledger.sqlite3", dry_run=False) == 1
    summary = summaries(tmp_path / "logs")[0]
    assert summary["mode"] == "SEND" and summary["exit_code"] == 1
    assert [entry["status"] for entry in summary["results"]] == ["SENT", "FAILED_UNCERTAIN", "SKIPPED_NO_DATA"]
    assert summary["results"][0]["provider_message_id"] == "ses-accepted-123"
    assert "ses-accepted-123" in summary["results"][0]["reason"]
    assert sender.call_count == 2


@pytest.mark.parametrize("status,expected,code", [("sent", "SKIPPED_ALREADY_SENT", 0), ("uncertain", "BLOCKED_PREVIOUS_DELIVERY", 1)])
def test_send_summary_explains_skipped_ledger_entries(tmp_path, monkeypatch, contact, periods, mappings, response_factory, status, expected, code):
    path = tmp_path / "ledger.sqlite3"
    ledger = DeliveryLedger(path)
    key = f"{contact.pipeline}:{contact.unit_id}:{periods.current.start}:{periods.current.end}"
    ledger.claim(key)
    ledger.finish(key, status)
    monkeypatch.setattr("survey_monitor.pipelines.survey.fetch_responses", MagicMock(return_value=[response_factory()]))
    monkeypatch.setattr("survey_monitor.runner.SESSettings.from_config", lambda: SESSettings("eu-central-1", "sender@example.com"))
    sender = MagicMock()
    monkeypatch.setattr("survey_monitor.runner.send_message", sender)
    assert run([contact], periods, mappings, output=tmp_path, timezone="Europe/Vienna", state_path=path, dry_run=False) == code
    assert summaries(tmp_path / "logs")[0]["results"][0]["status"] == expected
    assert not sender.called


def test_failed_data_export_still_records_all_selected_resorts(tmp_path, monkeypatch, contact, periods, mappings):
    contacts = [contact, replace(contact, unit_id=999, pipeline="tmona")]
    monkeypatch.setattr("survey_monitor.pipelines.survey.fetch_responses", MagicMock(side_effect=DataError("database unavailable")))
    with pytest.raises(DataError):
        run(contacts, periods, mappings, output=tmp_path, timezone="Europe/Vienna")
    summary = summaries(tmp_path / "logs")[0]
    assert len(summary["results"]) == 2
    assert summary["exit_code"] == 1
    assert {entry["status"] for entry in summary["results"]} == {"NOT_SENT_RUN_FAILED"}
    assert all("DataError" in entry["reason"] for entry in summary["results"])


def test_missing_ses_configuration_is_visible_for_each_eligible_resort(tmp_path, monkeypatch, contact, periods, mappings, response_factory):
    monkeypatch.setattr("survey_monitor.pipelines.survey.fetch_responses", MagicMock(return_value=[response_factory()]))
    monkeypatch.setattr("survey_monitor.runner.SESSettings.from_config", MagicMock(side_effect=ValueError("invalid SES configuration")))
    with pytest.raises(ValueError):
        run([contact], periods, mappings, output=tmp_path, timezone="Europe/Vienna", dry_run=False)
    assert summaries(tmp_path / "logs")[0]["results"][0]["status"] == "NOT_SENT_CONFIGURATION"


def test_each_run_has_its_own_log_and_custom_directory(tmp_path, monkeypatch, contact, periods, mappings):
    monkeypatch.setattr("survey_monitor.pipelines.survey.fetch_responses", MagicMock(return_value=[]))
    directory = tmp_path / "custom-logs"
    for name in ("First Resort", "Second Resort"):
        run([replace(contact, name=name)], periods, mappings, output=tmp_path, timezone="Europe/Vienna", log_dir=directory)
    assert len(list(directory.glob("*.log"))) == 2
    entries = summaries(directory)
    assert [entry["results"][0]["name"] for entry in entries] == ["First Resort", "Second Resort"]
    logs = sorted(directory.glob("*.log"))
    assert "Second Resort" not in logs[0].read_text(encoding="utf-8")
    assert "First Resort" not in logs[1].read_text(encoding="utf-8")
    assert not (tmp_path / "logs").exists()
