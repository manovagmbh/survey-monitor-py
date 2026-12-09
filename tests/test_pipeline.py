from dataclasses import replace
import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from botocore.exceptions import ClientError

from survey_monitor.analysis import build_report
from survey_monitor.cli import main
from survey_monitor.config import load_contacts, validate_address
from survey_monitor.mailer import DeliveryLedger, SESSettings
from survey_monitor.rendering import render_email
from survey_monitor.runner import run


def test_demo_cli_generates_all_pipelines_without_database_or_ses(tmp_path, monkeypatch):
    database = MagicMock(side_effect=AssertionError("Database accessed"))
    ses = MagicMock(side_effect=AssertionError("SES accessed"))
    settings = MagicMock(side_effect=AssertionError("SES settings accessed"))
    monkeypatch.setattr("survey_monitor.pipelines.survey.fetch_responses", database)
    monkeypatch.setattr("survey_monitor.runner.send_message", ses)
    monkeypatch.setattr("survey_monitor.runner.SESSettings.from_config", settings)
    monkeypatch.setattr("boto3.Session", MagicMock(side_effect=AssertionError("AWS credential lookup attempted")))
    # Personal date-window settings must not change this fixed demo scenario.
    config = tmp_path / "settings.toml"
    config.write_text("", encoding="utf-8")
    mappings = Path(__file__).parents[1] / "config/mappings.json"
    assert main(["--config", str(config), "--mappings", str(mappings), "--demo", "--as-of", "2026-11-11", "--output", str(tmp_path), "--recipients", str(tmp_path / "recipients.csv"), "--virtual-units", str(tmp_path / "virtual_units.json"), "--dry_run"]) == 0
    files = list(tmp_path.glob("mails/*/*.html"))
    labels = {"samon_winter": "SAMON WINTER", "samon_sommer": "SAMON SOMMER", "tmona": "TMONA"}
    configured = json.loads(mappings.read_text(encoding="utf-8"))
    samon_sources = set(configured["samon_winter"]["source"]["labels"].values()) | {"App"}
    expected_sources = {
        "samon_winter": samon_sources,
        "samon_sommer": samon_sources,
        "tmona": set(configured["tmona"]["source"]["labels"].values()),
    }
    assert {path.parent.name for path in files} == labels.keys()
    for path in files:
        pipeline = path.parent.name
        html = path.read_text(encoding="utf-8")
        assert "DEMO" in html and "02.11.2026" in html and "Wochentage" in html
        assert f"{labels[pipeline]} · BEFRAGUNGSÜBERBLICK" in html
        assert html.count('scope="col"') == 5
        assert '<span style="color:#ffffff;">+20,0 %</span>' in html
        assert 'background-color:#131024;color:#ffffff;font-weight:700;">Gesamt</th>' in html
        assert html.count('background-color:#131024;color:#ffffff;font-weight:700;') == 5
        assert 'href="mailto:support@manova.at"' in html
        if pipeline == "tmona":
            assert '<span style="color:#A32626;">-' in html
        plain = path.with_suffix(".txt").read_text(encoding="utf-8")
        assert "support@manova.at" in plain
        plain_labels = [
            line.split(" | ", 1)[0] for line in plain.splitlines()
            if " | " in line and line.split(" | ", 2)[1].partition(" / ")[0].isdigit()
        ]
        assert set(plain_labels) == expected_sources[pipeline] | {"Gesamt"}
        assert len(plain_labels) == len(expected_sources[pipeline]) + 1
        assert all(html.count(f">{label}</th>") == 1 for label in expected_sources[pipeline])
        unused_source = "Partner Hotell" if pipeline == "tmona" else "Instagram Stories"
        assert f"{unused_source} | 0 / 0,0 % | 0 / 0,0 % | – | 0 / –" in plain
        for body in (html, plain):
            assert "Befragungsquellen" in body and "+20,0 %" in body and "Saison bis jetzt" in body
            assert "Vorperiode" not in body
            assert all(label not in body for label in ("ID " + path.stem.split("_")[0], "Herkunftsländer", "Durchschnittsalter", "Gesamtzufriedenheit", "Mittelwerte", "Auffällige Veränderungen", "Hinweise zur Datenbasis"))
        report = json.loads((tmp_path / "reports" / path.parent.name / path.with_suffix(".json").name).read_text(encoding="utf-8"))
        assert report["periods"]["previous"]["label"] not in html
        assert report["periods"]["season"]["label"] in html
        assert report["periods"]["season_year"]["label"] in plain
        assert set(report["distributions"]) == {"source"}
        assert {row["label"] for row in report["distributions"]["source"]} == expected_sources[pipeline]
        assert all(set(summary) == {"source", "count"} for summary in report["stats"].values())
        assert {"means", "mean_findings", "country_findings", "weighted"}.isdisjoint(report)
    assert not (tmp_path / "state").exists()
    assert not database.called and not ses.called and not settings.called


def test_actual_dry_run_queries_but_never_initializes_ses(tmp_path, monkeypatch, contact, periods, mappings, response_factory):
    database = MagicMock(return_value=[response_factory()])
    ses = MagicMock(side_effect=AssertionError("SES accessed"))
    monkeypatch.setattr("survey_monitor.pipelines.survey.fetch_responses", database)
    monkeypatch.setattr("survey_monitor.runner.SESSettings.from_config", ses)
    assert run([contact], periods, mappings, output=tmp_path, timezone="Europe/Vienna") == 0
    database.assert_called_once()
    assert not ses.called
    report = json.loads(next(tmp_path.glob("reports/*/*.json")).read_text(encoding="utf-8"))
    assert report["stats"]["current"]["count"] == 1


def test_one_batch_per_pipeline_aggregates_each_unit_and_period_independently(tmp_path, monkeypatch, periods, mappings, response_factory):
    from survey_monitor.models import Contact

    contacts = [Contact("samon_winter", 262552), Contact("samon_winter", 262510), Contact("tmona", 262552), Contact("tmona", 20258177)]
    responses = {
        "samon_winter": [
            response_factory(1, unit_id=262552, source="wlan"),
            response_factory(2, unit_id=262510, source="w"),
            response_factory(3, unit_id=262552, source="wlan"),
            response_factory(4, unit_id=262552, day=periods.previous.start),
            response_factory(5, unit_id=262510, day=periods.year.start),
            response_factory(6, unit_id=262552, day=periods.year.start),
        ],
        "tmona": [response_factory(7, unit_id=262552, source=("print", 51))],
    }
    database = MagicMock(side_effect=lambda pipeline, *_args, **_kwargs: responses[pipeline])
    monkeypatch.setattr("survey_monitor.pipelines.survey.fetch_responses", database)
    monkeypatch.setattr("survey_monitor.runner.SESSettings.from_config", MagicMock(side_effect=AssertionError("SES accessed")))

    assert run(contacts, periods, mappings, output=tmp_path, timezone="Europe/Vienna") == 0
    assert database.call_count == 2
    calls = database.call_args_list
    assert calls[0].args == ("samon_winter", [262552, 262510], periods)
    assert calls[1].args == ("tmona", [262552, 20258177], periods)
    reports = {}
    for path in tmp_path.glob("reports/*/*.json"):
        report = json.loads(path.read_text(encoding="utf-8"))
        reports[(report["pipeline"], report["unit_id"])] = report
    assert len(reports) == 4
    first = reports[("samon_winter", 262552)]["stats"]
    assert [first[key]["count"] for key in ("current", "previous", "year")] == [2, 1, 1]
    assert first["current"]["source"]["distribution"]["WLAN"] == {"count": 2, "weight": 2, "share": 100}
    assert reports[("samon_winter", 262510)]["stats"]["current"]["source"]["distribution"]["Website der Seilbahn"]["count"] == 1
    # A matching numeric ID in another pipeline remains a separate report.
    assert reports[("tmona", 262552)]["stats"]["current"]["source"]["distribution"]["Website"]["count"] == 1
    # An empty unit gets a report without another database query.
    empty = reports[("tmona", 20258177)]["stats"]["current"]
    assert empty["count"] == 0
    assert empty["source"]["distribution"]["Website"] == {"count": 0, "weight": 0, "share": None}


def test_delivery_failure_is_recorded_and_not_retried_implicitly(tmp_path, monkeypatch, contact, periods, mappings, response_factory):
    monkeypatch.setattr("survey_monitor.pipelines.survey.fetch_responses", MagicMock(return_value=[response_factory()]))
    monkeypatch.setattr("survey_monitor.runner.SESSettings.from_config", lambda: SESSettings("eu-central-1", "sender@example.com"))
    sender = MagicMock(side_effect=OSError("disconnected"))
    monkeypatch.setattr("survey_monitor.runner.send_message", sender)
    kwargs = dict(output=tmp_path, timezone="Europe/Vienna", dry_run=False, state_path=tmp_path / "state.sqlite3")
    assert run([contact], periods, mappings, **kwargs) == 1
    assert run([contact], periods, mappings, **kwargs) == 1
    assert sender.call_count == 1
    assert run([contact], periods, mappings, resend=True, **kwargs) == 1
    assert sender.call_count == 2


def test_ses_throttling_defers_and_retries_without_resending_successes(tmp_path, monkeypatch, contact, periods, mappings, response_factory):
    other = replace(contact, unit_id=999)
    monkeypatch.setattr("survey_monitor.pipelines.survey.fetch_responses", lambda *args, **kwargs: [response_factory(), response_factory(unit_id=999)])
    throttle = ClientError({"Error": {"Code": "TooManyRequestsException"}, "ResponseMetadata": {"HTTPStatusCode": 429}}, "SendEmail")
    rejected = ClientError({"Error": {"Code": "MessageRejected"}, "ResponseMetadata": {"HTTPStatusCode": 400}}, "SendEmail")
    results = iter([throttle, "other-accepted", throttle, throttle, "first-accepted", rejected])
    now = 0.0
    send_attempts = []

    def advance(delay):
        nonlocal now
        now += delay

    def send(message, recipient, settings, *, wait_for_slot):
        send_attempts.append((recipient.unit_id, now))
        result = next(results)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr("survey_monitor.runner.monotonic", lambda: now)
    monkeypatch.setattr("survey_monitor.runner.sleep", advance)
    monkeypatch.setattr("survey_monitor.runner.send_message", send)
    state_path = tmp_path / "state.sqlite3"
    kwargs = dict(output=tmp_path, timezone="Europe/Vienna", dry_run=False, state_path=state_path,
                  ses_config={"region": "eu-central-1", "sender": "sender@example.com"})
    assert run([contact, other], periods, mappings, **kwargs) == 1
    assert send_attempts == [(contact.unit_id, 0), (999, 0), (contact.unit_id, 2), (contact.unit_id, 6)]
    assert run([contact, other], periods, mappings, **kwargs) == 0
    assert send_attempts[4:] == [(contact.unit_id, 6)]
    assert run([contact], periods, mappings, resend=True, **kwargs) == 1
    assert run([contact, other], periods, mappings, **kwargs) == 0
    assert send_attempts[5:] == [(contact.unit_id, 6)]


def test_successful_delivery_is_skipped_on_rerun(tmp_path, monkeypatch, contact, periods, mappings, response_factory):
    monkeypatch.setattr("survey_monitor.pipelines.survey.fetch_responses", MagicMock(return_value=[response_factory()]))
    monkeypatch.setattr("survey_monitor.runner.SESSettings.from_config", lambda: SESSettings("eu-central-1", "sender@example.com"))
    sender = MagicMock()
    monkeypatch.setattr("survey_monitor.runner.send_message", sender)
    kwargs = dict(output=tmp_path, timezone="Europe/Vienna", dry_run=False, state_path=tmp_path / "state.sqlite3")
    assert run([contact], periods, mappings, **kwargs) == 0
    assert run([contact], periods, mappings, **kwargs) == 0
    assert sender.call_count == 1


def test_unconfigured_eligible_recipient_blocks_send(tmp_path, monkeypatch, contact, periods, mappings, response_factory):
    from dataclasses import replace
    database = MagicMock(return_value=[response_factory()])
    monkeypatch.setattr("survey_monitor.pipelines.survey.fetch_responses", database)
    with pytest.raises(ValueError, match="email address"):
        run([replace(contact, emails=())], periods, mappings, output=tmp_path, timezone="Europe/Vienna", dry_run=False)
    assert database.called


def test_html_escapes_names_greetings_and_database_labels(contact, periods, mappings, response_factory):
    from dataclasses import replace
    report = build_report(
        replace(contact, name="<script>alert(1)</script>", greeting="<b>Liebes Team,</b>"),
        [
            response_factory(source="<img src=x onerror=alert(1)>"),
            response_factory(2, source="Previous only", day=periods.previous.start),
        ],
        periods, mappings["samon_winter"],
    )
    report["demo"] = False
    _, html, plain = render_email(report)
    assert "<script>" not in html and "<img src=x" not in html
    assert "&lt;script&gt;" in html and "&lt;img src=x" in html and "&lt;b&gt;Liebes Team," in html
    assert "Befragungsquellen" in plain
    assert "Previous only" not in html and "Previous only" not in plain


def test_mail_uses_a_generic_name_when_only_the_internal_id_is_available(contact, periods, mappings):
    from dataclasses import replace

    report = build_report(replace(contact, name=""), [], periods, mappings[contact.pipeline])
    subject, html, plain = render_email(report)
    assert subject.startswith("SAMON WINTER | ")
    assert str(contact.unit_id) not in subject and str(contact.unit_id) not in plain
    assert "Ihr Betrieb</h1>" in html and "Betrieb " + str(contact.unit_id) not in html


def test_csv_contacts_can_include_multiple_addresses(tmp_path):
    path = tmp_path / "recipients.csv"
    path.write_text('pipeline,unit_id,email,greeting,enabled\nsamon_winter,262552,a@example.com;b@example.com,"Liebes Team,",true\ntmona,5,c@example.com,Hi,false\n', encoding="utf-8")
    contacts = load_contacts(path)
    assert len(contacts) == 1
    assert contacts[0].emails == ("a@example.com", "b@example.com")


@pytest.mark.parametrize("value", ["bad", "Name <a@example.com>", "a@example.com\nBcc: b@example.com"])
def test_invalid_email_addresses(value):
    with pytest.raises(ValueError):
        validate_address(value)


@pytest.mark.parametrize("args", [["--demo", "--send"], ["--demo", "--unit-id", "1"], ["--demo", "--period", "custom"], ["--demo", "--resend"]])
def test_invalid_cli_combinations_fail(args):
    assert main(args) == 1
