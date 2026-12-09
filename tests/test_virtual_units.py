from dataclasses import replace
import json
from unittest.mock import MagicMock

import pytest

from survey_monitor.config import combine_contacts, load_virtual_contacts
from survey_monitor.mailer import SESSettings
from survey_monitor.models import Contact
from survey_monitor.runner import run


def write_virtual(path, **changes):
    entry = dict(id="resort-123-125", pipeline="samon_winter", unit_ids=[123, 124, 125], name="Gemeinsames Resort", greeting="Liebes Team,", email="resort@example.com", enabled=True)
    entry.update(changes)
    path.write_text(json.dumps({"virtual_units": [entry]}), encoding="utf-8")
    return entry


def test_virtual_units_replace_their_individual_csv_rows(tmp_path):
    path = tmp_path / "virtual.json"
    write_virtual(path)
    virtual = load_virtual_contacts(path)
    contacts = combine_contacts([Contact("samon_winter", 123), Contact("samon_winter", 124), Contact("samon_winter", 999), Contact("tmona", 123)], virtual)
    assert [(contact.pipeline, contact.unit_id) for contact in contacts] == [("samon_winter", 999), ("tmona", 123), ("samon_winter", "virtual_resort-123-125")]
    assert virtual[0].source_unit_ids == (123, 124, 125)
    assert virtual[0].emails == ("resort@example.com",)


@pytest.mark.parametrize("changes", [{"unit_ids": [123, 123]}, {"unit_ids": [123]}, {"unit_ids": [True, 124]}, {"unit_ids": [123, "124"]}, {"pipeline": "wrong"}, {"id": "../../unsafe"}, {"email": "a@example.com;b@example.com"}, {"enabled": "true"}])
def test_invalid_virtual_units_fail(tmp_path, changes):
    path = tmp_path / "virtual.json"
    write_virtual(path, **changes)
    with pytest.raises(ValueError):
        load_virtual_contacts(path)


def test_overlapping_virtual_groups_fail_instead_of_sending_twice(tmp_path):
    path = tmp_path / "virtual.json"
    first = write_virtual(path)
    second = dict(first, id="second", unit_ids=[125, 126])
    path.write_text(json.dumps({"virtual_units": [first, second]}), encoding="utf-8")
    with pytest.raises(ValueError, match="only once"):
        load_virtual_contacts(path)


def test_disabled_virtual_groups_do_not_hide_individual_contacts(tmp_path):
    path = tmp_path / "virtual.json"
    write_virtual(path, enabled=False)
    assert combine_contacts([Contact("samon_winter", 123)], load_virtual_contacts(path)) == [Contact("samon_winter", 123)]


@pytest.mark.parametrize("identifier", ["resort-123-125", "virtual_custom"])
def test_cli_selects_one_virtual_group_with_its_configured_members(tmp_path, monkeypatch, identifier):
    from pathlib import Path
    from survey_monitor.cli import main

    path = tmp_path / "virtual_units.json"
    write_virtual(path, id=identifier)
    (tmp_path / "recipients.csv").write_text("pipeline,unit_id,email\nsamon_winter,123,individual@example.com\nsamon_winter,999,other@example.com\n", encoding="utf-8")
    source = Path(__file__).parents[1] / "config" / "mappings.json"
    (tmp_path / "mappings.json").write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
    settings = tmp_path / "settings.toml"
    settings.write_text('[report]\npipeline="samon_winter"\n', encoding="utf-8")
    runner = MagicMock(return_value=0)
    monkeypatch.setattr("survey_monitor.cli.run", runner)
    assert main(["--config", str(settings), "--virtual-unit", identifier, "--dry-run"]) == 0
    selected = runner.call_args.args[0]
    assert len(selected) == 1
    assert selected[0].source_unit_ids == (123, 124, 125)
    assert selected[0].emails == ("resort@example.com",)
    assert selected[0].unit_id == f"virtual_{identifier}"


def test_virtual_unit_pools_raw_answers_and_sends_one_source_report(tmp_path, monkeypatch, periods, mappings, response_factory):
    virtual = Contact("samon_winter", "virtual_resort", "Resort", emails=("resort@example.com",), member_unit_ids=(123, 124, 125))
    rows = [response_factory(1, unit_id=123, source="qr"), response_factory(2, unit_id=124, source="qr_mail"), response_factory(3, unit_id=125, source="w", day=periods.year.start)]
    database = MagicMock(return_value=rows)
    sender = MagicMock()
    monkeypatch.setattr("survey_monitor.pipelines.survey.fetch_responses", database)
    monkeypatch.setattr("survey_monitor.runner.send_message", sender)
    monkeypatch.setattr("survey_monitor.runner.SESSettings.from_config", lambda: SESSettings("eu-central-1", "sender@example.com"))
    assert run([virtual], periods, mappings, output=tmp_path, timezone="Europe/Vienna", dry_run=False, state_path=tmp_path / "ledger.sqlite3") == 0
    assert database.call_args.args[1] == [123, 124, 125]
    sender.assert_called_once()
    report = json.loads(next(tmp_path.glob("reports/samon_winter/*.json")).read_text(encoding="utf-8"))
    assert report["stats"]["current"]["count"] == 2
    assert report["stats"]["year"]["count"] == 1
    assert report["stats"]["current"]["source"]["distribution"]["QR-Code"]["count"] == 2
    assert report["stats"]["year"]["source"]["distribution"]["Website der Seilbahn"]["count"] == 1
    assert report["source_unit_ids"] == [123, 124, 125]
    assert report["send_eligible"] is True
    assert len(list(tmp_path.glob("mails/samon_winter/*.html"))) == 1


@pytest.mark.parametrize("current,previous,year,expected", [(True, False, False, 1), (False, False, True, 1), (False, True, False, 0), (False, False, False, 0)])
def test_only_current_or_year_data_qualifies_for_delivery(tmp_path, monkeypatch, periods, mappings, contact, response_factory, current, previous, year, expected):
    rows = [response_factory(index, day=getattr(periods, key).start) for index, (key, present) in enumerate((("current", current), ("previous", previous), ("year", year))) if present]
    monkeypatch.setattr("survey_monitor.pipelines.survey.fetch_responses", MagicMock(return_value=rows))
    settings = MagicMock(return_value=SESSettings("eu-central-1", "sender@example.com"))
    sender = MagicMock()
    monkeypatch.setattr("survey_monitor.runner.SESSettings.from_config", settings)
    monkeypatch.setattr("survey_monitor.runner.send_message", sender)
    assert run([contact], periods, mappings, output=tmp_path, timezone="Europe/Vienna", dry_run=False, state_path=tmp_path / "ledger.sqlite3") == 0
    assert sender.call_count == expected
    assert settings.call_count == expected
    assert (tmp_path / "ledger.sqlite3").exists() == bool(expected)
    report = json.loads(next(tmp_path.glob("reports/samon_winter/*.json")).read_text(encoding="utf-8"))
    assert report["send_eligible"] == bool(expected)


def test_empty_report_needs_no_recipient_or_ses_settings(tmp_path, monkeypatch, periods, mappings, contact):
    monkeypatch.setattr("survey_monitor.pipelines.survey.fetch_responses", MagicMock(return_value=[]))
    monkeypatch.setattr("survey_monitor.runner.SESSettings.from_config", MagicMock(side_effect=AssertionError("SES configured")))
    assert run([replace(contact, emails=())], periods, mappings, output=tmp_path, timezone="Europe/Vienna", dry_run=False) == 0


def test_dry_run_keeps_previews_for_reports_that_would_be_skipped(tmp_path, monkeypatch, periods, mappings, contact):
    monkeypatch.setattr("survey_monitor.pipelines.survey.fetch_responses", MagicMock(return_value=[]))
    assert run([contact], periods, mappings, output=tmp_path, timezone="Europe/Vienna") == 0
    assert len(list(tmp_path.glob("mails/samon_winter/*.html"))) == 1
    report = json.loads(next(tmp_path.glob("reports/samon_winter/*.json")).read_text(encoding="utf-8"))
    assert report["send_eligible"] is False
