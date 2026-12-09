from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from survey_monitor.analysis import build_report
from survey_monitor.cli import main
from survey_monitor.mailer import DeliveryLedger, report_key
from survey_monitor.models import Contact, PreparedMail
from survey_monitor.rendering import render_email
from survey_monitor.review_queue import ReviewConflict, ReviewQueue
from survey_monitor.review_ui import create_app, ensure_review_ui
from survey_monitor.runner import run
from survey_monitor.settings import load_settings


@pytest.fixture
def settings(tmp_path):
    path = tmp_path / "settings.toml"
    path.write_text('[ses]\nregion="eu-central-1"\nsender="sender@example.com"\naws_access_key_id="fake-access"\naws_secret_access_key="fake-secret"\n', encoding="utf-8")
    settings, _ = load_settings(path)
    settings["paths"]["output"] = tmp_path
    return settings


@pytest.fixture
def mail_factory(tmp_path, mappings, periods, response_factory):
    def make(unit_id=262552, current=1, year=0, previous=0, **contact_fields):
        contact = Contact("samon_winter", unit_id, f"Test Resort {unit_id}", emails=(f"client{unit_id}@example.com",))
        contact = replace(contact, **contact_fields)
        responses = [response_factory(index, unit_id=unit_id, day=window.start) for window, count in ((periods.current, current), (periods.previous, previous), (periods.year, year)) for index in range(count)]
        report = build_report(contact, responses, periods, mappings[contact.pipeline])
        report.update(demo=False, send_eligible=bool(current or year))
        subject, html, plain = render_email(report)
        path = tmp_path / f"{unit_id}.html"
        path.write_text(html, encoding="utf-8")
        return PreparedMail(contact, report, subject, html, plain, path)
    return make


@pytest.fixture
def queue(tmp_path):
    return ReviewQueue(tmp_path / "review.sqlite3")


@pytest.fixture
def enqueue(tmp_path, periods, queue):
    def add(mails, **kwargs):
        identifier = queue.enqueue(mails, periods, output=tmp_path, timezone="Europe/Vienna", state_path=tmp_path / "deliveries.sqlite3", log_dir=tmp_path / "logs", **kwargs)
        return queue.get(identifier)
    return add


@pytest.fixture
def app(settings, queue, monkeypatch):
    monkeypatch.setattr("boto3.Session", MagicMock(side_effect=AssertionError("No real AWS access in UI tests")))
    app = create_app(settings=settings, queue_path=queue.path)
    app.config["TESTING"] = True
    return app


def approve(client, batch, selected, emails=None):
    data = {"token": batch["token"], "selected": selected}
    data.update({"email_" + identifier: value for identifier, value in (emails or {}).items()})
    return client.post(f"/batches/{batch['id']}/send", data=data)


def test_manual_generation_batches_queries_and_keeps_empty_rows(tmp_path, monkeypatch, periods, mappings, response_factory):
    contacts = [Contact("samon_winter", 262552, emails=("a@example.com",)), Contact("samon_winter", 123, emails=("b@example.com",))]
    database = MagicMock(return_value=[response_factory()])
    ses = MagicMock(side_effect=AssertionError("No SES during preparation"))
    monkeypatch.setattr("survey_monitor.pipelines.survey.fetch_responses", database)
    monkeypatch.setattr("survey_monitor.runner.SESSettings.from_config", ses)
    assert run(contacts, periods, mappings, output=tmp_path, timezone="Europe/Vienna", dry_run=False, manual_check_ui=True) == 0
    assert database.call_count == 1
    batch = ReviewQueue(tmp_path / "state/review_queue.sqlite3").latest()
    assert [item["mail"].report["stats"]["current"]["count"] for item in batch["items"]] == [1, 0]
    summary = json.loads(next(tmp_path.glob("logs/*.json")).read_text(encoding="utf-8"))
    assert summary["counts"] == {"QUEUED_MANUAL_REVIEW": 2}
    assert summary["mode"] == "MANUAL_REVIEW"
    assert not ses.called


def test_reminder_uses_real_preparation_and_review_without_survey_fields(tmp_path, monkeypatch):
    from survey_monitor import cli, config, pipelines, settings as settings_module
    from survey_monitor.pipelines import mock_daily

    # Register the template only for this test and exercise the public CLI and UI.
    registered = (*pipelines.PIPELINES, "mock_daily")
    for module in (pipelines, config, cli, settings_module):
        monkeypatch.setattr(module, "PIPELINES", registered)
    monkeypatch.setattr(mock_daily, "fetch_rows", lambda context: [{"unit_id": 101, "pending_count": 4}])
    monkeypatch.setattr(cli, "ensure_review_ui", lambda *args, **kwargs: None)
    path = tmp_path / "settings.toml"
    path.write_text('[report]\npipeline=["mock_daily"]\n[paths]\noutput="output"\n', encoding="utf-8")
    (tmp_path / "recipients.csv").write_text(
        "pipeline,unit_id,email\nmock_daily,101,one@example.com\nmock_daily,102,two@example.com\n", encoding="utf-8",
    )
    assert cli.main(["--config", str(path), "--demo", "--manual-check-ui"]) == 0

    app = create_app(config_path=path)
    client = app.test_client()
    batch = app.config["REVIEW_QUEUE"].latest()
    eligible, skipped = batch["items"]
    assert eligible["mail"].report["pending_count"] == 4
    assert "stats" not in eligible["mail"].report
    assert skipped["mail"].report["send_eligible"] is False
    index = client.get("/")
    assert index.status_code == 200
    assert "Keine offenen Befragungsaufgaben." in index.get_data(as_text=True)
    assert b"Antworten aktuell" not in index.data
    body = client.get(f"/mail/{batch['id']}/{eligible['id']}")
    assert body.status_code == 200
    assert b"Open items: 4" in body.data
    assert approve(client, batch, [skipped["id"]]).status_code == 409
    assert approve(client, batch, [eligible["id"]]).status_code == 303


def test_ui_and_mail_preview_are_read_only_and_frozen(app, queue, enqueue, mail_factory):
    mail = mail_factory(current=2, year=1, name='<script>alert("x")</script>')
    batch = enqueue([mail, mail_factory(2, current=0, previous=4, pipeline="tmona")])
    mail.path.write_text("overwritten by a future run", encoding="utf-8")
    client = app.test_client()
    index = client.get("/")
    assert index.status_code == 200
    assert b"&lt;script&gt;" in index.data and b"<script>alert" not in index.data
    assert b'recipient-row no-data' in index.data
    assert b'data-no-data="true"' in index.data
    assert b"checked" not in index.data
    assert b"fake-secret" not in index.data
    assert b"Aktuell / Vorjahreszeitraum" in index.data and b"Saison bis jetzt" in index.data
    assert b"<strong>2 / 1</strong>" in index.data and b'class="change-positive">+100,0 %' in index.data
    assert all(f'data-sort="{field}"'.encode() in index.data for field in ("pipeline", "yearPercent", "seasonPercent"))
    assert b'<option value="tmona">TMONA</option>' in index.data
    assert b'data-pipeline="samon_winter" data-year-percent="100.0" data-season-percent="100.0"' in index.data
    assert b'data-pipeline="tmona" data-year-percent="" data-season-percent=""' in index.data
    assert all(label not in index.get_data(as_text=True) for label in ("Ø Alter", "Ø Zufriedenheit", "Häufigste Herkunft"))
    item_id = batch["items"][0]["id"]
    preview = client.get(f"/preview/{batch['id']}/{item_id}")
    assert preview.status_code == 200 and b'sandbox=""' in preview.data
    html = client.get(f"/mail/{batch['id']}/{item_id}")
    assert html.get_data(as_text=True) == mail.html
    assert "sandbox;" in html.headers["Content-Security-Policy"]
    assert client.get("/static/review.css").status_code == 200
    assert client.get("/static/review.js").status_code == 200
    assert client.get("/logo.png").mimetype == "image/png"
    assert queue.get(batch["id"])["status"] == "pending"


@pytest.mark.parametrize("snapshot", ["with_season", "without_season", "retired_metrics"])
def test_legacy_draft_uses_the_current_template_for_preview_and_delivery(app, queue, enqueue, mail_factory, monkeypatch, snapshot):
    mail = mail_factory(current=2, year=1)
    legacy_report = dict(mail.report)
    if snapshot != "with_season":
        legacy_report.pop("changes")
        legacy_report.pop("mail_name")
        for field in ("stats", "periods"):
            legacy_report[field] = {key: dict(mail.report[field][key]) for key in ("current", "previous", "year")}
    if snapshot == "retired_metrics":
        legacy_report.update(means=[{"label": "Durchschnittsalter"}], warnings=["Gewichtshinweis"], weighted=True)
        legacy_report["stats"]["current"]["age"] = {"mean": 40}
    old_body = "SAMON_WINTER · Vorperiode / Vorjahr"
    old_html = f'<p style="border-left:2px solid #70B4A0;">{old_body}</p>'
    batch = enqueue([replace(mail, report=legacy_report, subject="SAMON_WINTER", html=old_html, plain=old_body)])
    item_id = batch["items"][0]["id"]
    with queue.connection() as connection, connection:
        payload = json.loads(connection.execute("SELECT payload FROM review_items WHERE id=?", (item_id,)).fetchone()[0])
        payload["template_version"] = 2
        connection.execute("UPDATE review_items SET payload=? WHERE id=?", (json.dumps(payload), item_id))
    client = app.test_client()
    missing_season = snapshot != "with_season"
    assert (b"Saisondaten fehlen in diesem Entwurf" in client.get("/").data) == missing_season
    preview = client.get(f"/mail/{batch['id']}/{item_id}").get_data(as_text=True)
    assert all(label in preview for label in ("SAMON WINTER", "Saison bis jetzt", "WLAN", "+100,0 %"))
    assert "Vorperiode" not in preview
    assert "border-left" not in preview
    assert (mail.report["periods"]["season"]["label"] in preview) != missing_season

    sender = MagicMock(return_value="ses-message-id")
    monkeypatch.setattr("survey_monitor.runner.send_message", sender)
    assert approve(client, batch, [item_id]).status_code == 303
    message = sender.call_args.args[0]
    assert message["Subject"].startswith("SAMON WINTER | ")
    for subtype in ("plain", "html"):
        body = message.get_body(preferencelist=(subtype,)).get_content()
        assert "WLAN" in body and "+100,0 %" in body and "Vorperiode" not in body


def test_only_selected_sent_and_no_data_override_is_logged(app, queue, enqueue, mail_factory, monkeypatch, tmp_path):
    batch = enqueue([mail_factory(), mail_factory(2), mail_factory(3, current=0, year=0, previous=8)])
    sender = MagicMock(return_value="ses-message-id")
    monkeypatch.setattr("survey_monitor.runner.send_message", sender)
    selected = [batch["items"][0]["id"], batch["items"][2]["id"]]
    response = approve(app.test_client(), batch, selected)
    assert response.status_code == 303
    assert [call.args[1].unit_id for call in sender.call_args_list] == [262552, 3]
    finished = queue.get(batch["id"])
    assert finished["status"] == "complete"
    statuses = [row["status"] for row in finished["result"]["results"]]
    assert statuses == ["SENT", "MANUAL_NOT_SELECTED", "SENT"]
    assert "trotz fehlender Antworten" in finished["result"]["results"][2]["reason"]
    summary = json.loads(next(tmp_path.glob("logs/*.json")).read_text(encoding="utf-8"))
    assert summary["mode"] == "MANUAL_SEND"
    assert summary["counts"] == {"MANUAL_NOT_SELECTED": 1, "SENT": 2}
    assert "ERGEBNIS | SENT" in next(tmp_path.glob("logs/*.log")).read_text(encoding="utf-8")
    assert b"Keine Mails zur Freigabe" in app.test_client().get("/").data
    assert app.test_client().get("/api/state").json["status"] == "empty"
    assert approve(app.test_client(), batch, selected).status_code == 409
    assert sender.call_count == 2
    assert app.test_client().get(f"/mail/{batch['id']}/{selected[0]}").status_code == 404
    enqueue([mail_factory(4)])
    assert app.test_client().get("/api/state").json["status"] == "pending"


def test_no_selection_closes_list_without_ses_config(app, queue, enqueue, mail_factory, settings):
    settings["ses"]["sender"] = ""
    batch = enqueue([mail_factory()])
    assert approve(app.test_client(), batch, []).status_code == 303
    assert queue.get(batch["id"])["result"]["results"][0]["status"] == "MANUAL_NOT_SELECTED"


def test_demo_approval_never_initializes_ses(app, enqueue, mail_factory, queue, monkeypatch):
    ses = MagicMock(side_effect=AssertionError("Demo must not initialize SES"))
    monkeypatch.setattr("survey_monitor.review_ui.SESSettings.from_config", ses)
    batch = enqueue([mail_factory()], demo=True)
    assert approve(app.test_client(), batch, [batch["items"][0]["id"]]).status_code == 303
    assert queue.get(batch["id"])["result"]["results"][0]["status"] == "DEMO_NOT_SENT"


def test_invalid_ses_configuration_leaves_list_pending(app, enqueue, mail_factory, settings, queue):
    settings["ses"]["sender"] = ""
    batch = enqueue([mail_factory()])
    response = approve(app.test_client(), batch, [batch["items"][0]["id"]])
    assert response.status_code == 400 and b"ses.sender" in response.data
    assert queue.get(batch["id"])["status"] == "pending"


def test_send_error_clears_batch_and_preserves_uncertain_status(app, enqueue, mail_factory, monkeypatch, queue, tmp_path):
    mail = mail_factory()
    batch = enqueue([mail])
    sender = MagicMock(side_effect=OSError("secret-credential-must-not-appear"))
    monkeypatch.setattr("survey_monitor.runner.send_message", sender)
    assert approve(app.test_client(), batch, [batch["items"][0]["id"]]).status_code == 303
    result = queue.get(batch["id"])["result"]
    assert result["exit_code"] == 1
    assert result["results"][0]["status"] == "FAILED_UNCERTAIN"
    assert DeliveryLedger.read_status(tmp_path / "deliveries.sqlite3", report_key(mail.report)) == "uncertain"
    assert b"Fehler" in app.test_client().get("/").data
    assert "secret-credential" not in Path(result["log_path"]).read_text(encoding="utf-8")


def test_missing_recipient_and_already_sent_cannot_be_selected(app, enqueue, mail_factory, tmp_path, queue):
    mail = mail_factory()
    ledger = DeliveryLedger(tmp_path / "deliveries.sqlite3")
    ledger.claim(report_key(mail.report))
    ledger.finish(report_key(mail.report), "sent")
    batch = enqueue([mail, mail_factory(2, emails=())])
    html = app.test_client().get("/").data
    assert b"Bereits versendet" in html and b"disabled" in html
    assert approve(app.test_client(), batch, [batch["items"][0]["id"]]).status_code == 409
    assert approve(app.test_client(), batch, [batch["items"][1]["id"]]).status_code == 400
    assert queue.get(batch["id"])["status"] == "pending"


def test_new_batch_supersedes_unapproved_list_and_stale_forms(app, enqueue, mail_factory, queue):
    old = enqueue([mail_factory()])
    newer = enqueue([mail_factory(2)])
    assert queue.get(old["id"])["status"] == "superseded"
    assert approve(app.test_client(), old, [old["items"][0]["id"]]).status_code == 409
    assert queue.latest()["id"] == newer["id"]


@pytest.mark.parametrize("token", ["", "wrong", "ungültig"])
def test_csrf_tokens_required(app, enqueue, mail_factory, token):
    batch = enqueue([mail_factory()])
    assert app.test_client().post(f"/batches/{batch['id']}/send", data={"token": token}).status_code == 403


def test_foreign_origin_and_nonlocal_network_are_denied(app):
    client = app.test_client()
    assert client.get("/", environ_overrides={"REMOTE_ADDR": "8.8.8.8"}).status_code == 403
    assert client.get("/", headers={"Host": "attacker.example"}).status_code == 403
    assert client.get("/", headers={"Host": "192.168.1.20:8080"}, environ_overrides={"REMOTE_ADDR": "192.168.1.30"}).status_code == 200
    assert client.post("/batches/any/send", headers={"Origin": "http://attacker.example"}).status_code == 403
    assert client.get("/", environ_overrides={"REMOTE_ADDR": "::ffff:127.0.0.1"}).status_code == 200


def test_optional_login(settings, queue):
    settings["review_ui"]["password"] = "test-pass"
    client = create_app(settings=settings, queue_path=queue.path).test_client()
    assert client.get("/").status_code == 401
    assert client.get("/", auth=("reviewer", "wrong")).status_code == 401
    assert client.get("/", auth=("reviewer", "test-pass")).status_code == 200
    assert client.get("/healthz").status_code == 200


def test_queue_snapshot_is_durable_and_claim_is_atomic(queue, enqueue, mail_factory):
    batch = enqueue([mail_factory()])
    assert ReviewQueue(queue.path).latest()["items"][0]["mail"].contact == batch["items"][0]["mail"].contact
    assert b"fake-secret" not in queue.path.read_bytes()
    item = batch["items"][0]["id"]
    def claim(_):
        try:
            ReviewQueue(queue.path).claim(batch["id"], batch["token"], [item])
            return True
        except ReviewConflict:
            return False
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(claim, range(2))) == [False, True]


def test_cross_batch_item_cannot_be_submitted(app, enqueue, mail_factory, queue):
    batch = enqueue([mail_factory()])
    assert approve(app.test_client(), batch, ["other-item"]).status_code == 400
    assert queue.get(batch["id"])["status"] == "pending"


@pytest.mark.parametrize("args,dry,manual", [([], False, False), (["--dry-run"], True, False), (["--manual-check-ui"], False, True), (["--send"], False, False)])
def test_cli_modes_are_explicit(tmp_path, monkeypatch, args, dry, manual):
    config = tmp_path / "settings.toml"
    config.write_text("", encoding="utf-8")
    contacts = tmp_path / "recipients.csv"
    contacts.write_text("pipeline,unit_id,email\nsamon_winter,1,client@example.com\n", encoding="utf-8")
    runner = MagicMock(return_value=0)
    ui = MagicMock()
    monkeypatch.setattr("survey_monitor.cli.run", runner)
    monkeypatch.setattr("survey_monitor.cli.ensure_review_ui", ui)
    mappings = Path(__file__).parents[1] / "config/mappings.json"
    assert main(["--config", str(config), "--recipients", str(contacts), "--mappings", str(mappings), *args]) == 0
    assert runner.call_args.kwargs["dry_run"] is dry
    assert runner.call_args.kwargs["manual_check_ui"] is manual
    assert ui.called is manual


def test_cli_service_starts_without_recipients_or_database(tmp_path, monkeypatch):
    config = tmp_path / "settings.toml"
    config.write_text("", encoding="utf-8")
    server = MagicMock()
    monkeypatch.setattr("survey_monitor.cli.serve_review_ui", server)
    monkeypatch.setattr("survey_monitor.cli.run", MagicMock(side_effect=AssertionError("No report generation")))
    assert main(["--config", str(config), "--serve-review-ui", "--ui-port", "8766"]) == 0
    assert server.call_args.args[0]["review_ui"]["port"] == 8766


def test_modes_are_mutually_exclusive():
    with pytest.raises(SystemExit):
        main(["--dry-run", "--manual-check-ui"])


def test_configured_unreachable_ui_keeps_queue_for_retry(settings, queue, monkeypatch):
    from urllib.error import URLError
    settings["review_ui"]["service_url"] = "http://review-ui:8080"
    monkeypatch.setattr("survey_monitor.review_ui.urlopen", MagicMock(side_effect=URLError("unreachable")))
    with pytest.raises(ValueError, match="batch is saved"):
        ensure_review_ui(settings, config_path=None, queue_path=queue.path)


def test_existing_ui_with_same_queue_allows_cron_to_exit(settings, queue, monkeypatch):
    from io import BytesIO
    response = BytesIO(json.dumps({"application": "survey-monitor-review", "queue_id": queue.instance_id}).encode())
    monkeypatch.delenv("REVIEW_UI_URL", raising=False)
    monkeypatch.setattr("survey_monitor.review_ui.urlopen", MagicMock(return_value=response))
    server = MagicMock(side_effect=AssertionError("Cron must reuse the persistent service"))
    monkeypatch.setattr("survey_monitor.review_ui.serve_review_ui", server)
    ensure_review_ui(settings, config_path=None, queue_path=queue.path)
    assert not server.called


def test_ui_reloads_ses_configuration_when_approved(settings, queue, enqueue, mail_factory, tmp_path, monkeypatch):
    batch = enqueue([mail_factory()])
    config = tmp_path / "settings.toml"
    config.write_text('[ses]\nregion="eu-west-1"\nsender="updated@example.com"\n', encoding="utf-8")
    sender = MagicMock(return_value="message-id")
    monkeypatch.setattr("survey_monitor.runner.send_message", sender)
    client = create_app(settings=settings, config_path=config, queue_path=queue.path).test_client()
    assert approve(client, batch, [batch["items"][0]["id"]]).status_code == 303
    assert sender.call_args.args[2].sender == "updated@example.com"
    assert sender.call_args.args[2].region == "eu-west-1"


def test_public_network_cannot_be_allowed(tmp_path):
    config = tmp_path / "settings.toml"
    config.write_text('[review_ui]\nallowed_networks=["0.0.0.0/0"]\n', encoding="utf-8")
    with pytest.raises(ValueError, match="private LAN"):
        load_settings(config)


def recipient_csv(path, mails):
    import csv
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["pipeline", "unit_id", "name", "greeting", "email", "enabled", "notes"])
        writer.writeheader()
        for mail in mails:
            contact = mail.contact
            writer.writerow(dict(pipeline=contact.pipeline, unit_id=contact.unit_id, name=contact.name, greeting=contact.greeting, email=";".join(contact.emails), enabled="true", notes="Preserve this field"))
    return path


def test_edited_addresses_are_saved_before_ses_and_used_in_message(app, enqueue, mail_factory, settings, monkeypatch, queue):
    import csv
    first, second = mail_factory(), mail_factory(2)
    other_pipeline = mail_factory(pipeline="tmona")
    path = recipient_csv(settings["paths"]["recipients"], [first, second, other_pipeline])
    batch = enqueue([first, second])
    first_id, second_id = [item["id"] for item in batch["items"]]
    def send(message, contact, _settings, *, wait_for_slot):
        with path.open(encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
        assert rows[0]["email"] == "new@example.com;extra@example.com"
        assert rows[1]["email"] == "unchecked@example.com"
        assert rows[2]["email"] == other_pipeline.contact.emails[0]
        assert all(row["notes"] == "Preserve this field" for row in rows)
        assert contact.emails == ("new@example.com", "extra@example.com")
        assert str(message["To"]) == "new@example.com, extra@example.com"
        return "edited-recipient-message"
    sender = MagicMock(side_effect=send)
    monkeypatch.setattr("survey_monitor.runner.send_message", sender)
    response = approve(app.test_client(), batch, [first_id], {first_id: "new@example.com; extra@example.com;new@example.com", second_id: "unchecked@example.com"})
    assert response.status_code == 303
    sender.assert_called_once()
    saved = queue.get(batch["id"])
    assert saved["items"][0]["mail"].contact.emails == ("new@example.com", "extra@example.com")
    assert [row["status"] for row in saved["result"]["results"]] == ["SENT", "MANUAL_NOT_SELECTED"]
    assert path.read_bytes().startswith(b"\xef\xbb\xbf")


def test_empty_address_can_be_filled_and_new_recipient_csv_created(app, enqueue, mail_factory, settings, monkeypatch):
    from survey_monitor.config import load_contacts
    batch = enqueue([mail_factory(emails=())])
    item_id = batch["items"][0]["id"]
    html = app.test_client().get("/").get_data(as_text=True)
    assert f'name="email_{item_id}"' in html
    assert 'data-locked="false"' in html
    sender = MagicMock(return_value="filled-address")
    monkeypatch.setattr("survey_monitor.runner.send_message", sender)
    assert approve(app.test_client(), batch, [item_id], {item_id: "filled@example.com"}).status_code == 303
    assert load_contacts(settings["paths"]["recipients"])[0].emails == ("filled@example.com",)
    assert sender.call_args.args[1].emails == ("filled@example.com",)


def test_address_edit_without_ses_is_saved_but_not_approved(app, enqueue, mail_factory, settings, monkeypatch, queue):
    from survey_monitor.config import load_contacts
    mail = mail_factory()
    path = recipient_csv(settings["paths"]["recipients"], [mail])
    batch = enqueue([mail])
    item_id = batch["items"][0]["id"]
    settings["ses"]["sender"] = ""
    sender = MagicMock(return_value="fresh-explicit-approval")
    monkeypatch.setattr("survey_monitor.runner.send_message", sender)
    response = approve(app.test_client(), batch, [item_id], {item_id: "saved@example.com"})
    assert response.status_code == 400
    assert "Adressänderungen gespeichert" in response.get_data(as_text=True)
    assert load_contacts(path)[0].emails == ("saved@example.com",)
    pending = queue.get(batch["id"])
    assert pending["status"] == "pending" and not pending["items"][0]["selected"]
    assert pending["token"] != batch["token"]
    assert pending["items"][0]["mail"].contact.emails == ("saved@example.com",)
    assert not sender.called
    settings["ses"]["sender"] = "sender@example.com"
    assert app.test_client().get("/").status_code == 200
    assert not sender.called
    assert approve(app.test_client(), batch, [item_id]).status_code == 403
    assert approve(app.test_client(), pending, [item_id]).status_code == 303
    assert sender.call_count == 1


@pytest.mark.parametrize("value", ["NA", "Name <a@example.com>", "a@example.com\nBcc:other@example.com", "ümlaut@example.com"])
def test_invalid_edits_do_not_modify_file_or_send(app, enqueue, mail_factory, settings, monkeypatch, queue, value):
    mail = mail_factory()
    path = recipient_csv(settings["paths"]["recipients"], [mail])
    original = path.read_bytes()
    batch = enqueue([mail])
    item_id = batch["items"][0]["id"]
    sender = MagicMock(side_effect=AssertionError("Must not send invalid input"))
    monkeypatch.setattr("survey_monitor.runner.send_message", sender)
    response = approve(app.test_client(), batch, [item_id], {item_id: value})
    assert response.status_code == 400
    assert path.read_bytes() == original
    assert queue.get(batch["id"])["status"] == "pending"
    assert f'name="email_{item_id}"' in response.get_data(as_text=True)
    assert not sender.called


def test_addresses_can_be_saved_without_selecting_any_mail(app, enqueue, mail_factory, settings, queue):
    from survey_monitor.config import load_contacts
    mail = mail_factory()
    path = recipient_csv(settings["paths"]["recipients"], [mail])
    batch = enqueue([mail])
    item_id = batch["items"][0]["id"]
    settings["ses"]["sender"] = ""
    assert approve(app.test_client(), batch, [], {item_id: "future@example.com"}).status_code == 303
    assert load_contacts(path)[0].emails == ("future@example.com",)
    assert queue.get(batch["id"])["result"]["results"][0]["status"] == "MANUAL_NOT_SELECTED"


def test_demo_edits_do_not_write_real_recipient_files(app, enqueue, mail_factory, settings, queue, monkeypatch):
    mail = mail_factory()
    path = recipient_csv(settings["paths"]["recipients"], [mail])
    original = path.read_bytes()
    batch = enqueue([mail], demo=True)
    item_id = batch["items"][0]["id"]
    monkeypatch.setattr("survey_monitor.review_ui.save_address_edits", MagicMock(side_effect=AssertionError("Demo must not write recipient config")))
    assert approve(app.test_client(), batch, [item_id], {item_id: "demo@example.com"}).status_code == 303
    assert path.read_bytes() == original
    assert queue.get(batch["id"])["items"][0]["mail"].contact.emails == ("demo@example.com",)


def test_stale_or_replayed_form_cannot_rewrite_addresses(app, enqueue, mail_factory, settings):
    from survey_monitor.config import load_contacts
    mail = mail_factory()
    path = recipient_csv(settings["paths"]["recipients"], [mail])
    batch = enqueue([mail])
    item_id = batch["items"][0]["id"]
    assert approve(app.test_client(), batch, [], {item_id: "first@example.com"}).status_code == 303
    assert approve(app.test_client(), batch, [], {item_id: "stale@example.com"}).status_code == 409
    assert load_contacts(path)[0].emails == ("first@example.com",)


def test_external_address_change_is_not_silently_overwritten(app, enqueue, mail_factory, settings, queue):
    from survey_monitor.config import load_contacts
    mail = mail_factory()
    batch = enqueue([mail])
    path = recipient_csv(settings["paths"]["recipients"], [mail_factory(emails=("external@example.com",))])
    item_id = batch["items"][0]["id"]
    assert approve(app.test_client(), batch, [], {item_id: "stale@example.com"}).status_code == 409
    assert load_contacts(path)[0].emails == ("external@example.com",)
    assert queue.get(batch["id"])["status"] == "pending"


def test_write_failure_prevents_delivery_and_preserves_pending_batch(app, enqueue, mail_factory, settings, queue, monkeypatch):
    mail = mail_factory()
    path = recipient_csv(settings["paths"]["recipients"], [mail])
    original = path.read_bytes()
    batch = enqueue([mail])
    item_id = batch["items"][0]["id"]
    monkeypatch.setattr("survey_monitor.recipient_store.os.replace", MagicMock(side_effect=PermissionError("read-only mount")))
    sender = MagicMock(side_effect=AssertionError("No send before config was saved"))
    monkeypatch.setattr("survey_monitor.runner.send_message", sender)
    response = approve(app.test_client(), batch, [item_id], {item_id: "new@example.com"})
    assert response.status_code == 400
    assert "Schreibrechte" in response.get_data(as_text=True)
    assert queue.get(batch["id"])["status"] == "pending"
    assert path.read_bytes() == original
    assert not list(path.parent.glob(".recipients.csv.*.tmp"))
    assert not sender.called


def test_virtual_address_edits_update_only_group_config(app, enqueue, mail_factory, settings, monkeypatch):
    mail = mail_factory("virtual_resort", member_unit_ids=(123, 124))
    virtual_path = settings["paths"]["virtual_units"]
    group = {"id": "resort", "pipeline": "samon_winter", "unit_ids": [123, 124], "name": "Group", "email": mail.contact.emails[0], "enabled": True}
    virtual_path.write_text(json.dumps({"virtual_units": [group]}), encoding="utf-8")
    csv_path = recipient_csv(settings["paths"]["recipients"], [mail_factory(123), mail_factory(124)])
    original_csv = csv_path.read_bytes()
    batch = enqueue([mail])
    item_id = batch["items"][0]["id"]
    sender = MagicMock(return_value="virtual-message")
    monkeypatch.setattr("survey_monitor.runner.send_message", sender)
    assert approve(app.test_client(), batch, [item_id], {item_id: "group@example.com"}).status_code == 303
    updated = json.loads(virtual_path.read_text(encoding="utf-8"))["virtual_units"][0]
    assert updated == {**group, "email": "group@example.com"}
    assert csv_path.read_bytes() == original_csv
    assert sender.call_args.args[1].emails == ("group@example.com",)


def test_virtual_units_still_accept_only_one_address(app, enqueue, mail_factory, settings, queue):
    batch = enqueue([mail_factory("virtual_group", member_unit_ids=(123, 124))])
    item_id = batch["items"][0]["id"]
    assert approve(app.test_client(), batch, [], {item_id: "one@example.com;two@example.com"}).status_code == 400
    assert not settings["paths"]["virtual_units"].exists()
    assert queue.get(batch["id"])["status"] == "pending"


def test_batch_remembers_custom_recipient_file(app, enqueue, mail_factory, settings, tmp_path):
    from survey_monitor.config import load_contacts
    mail = mail_factory()
    custom = recipient_csv(tmp_path / "custom.csv", [mail])
    default = recipient_csv(settings["paths"]["recipients"], [mail])
    original_default = default.read_bytes()
    batch = enqueue([mail], recipients_path=custom)
    item_id = batch["items"][0]["id"]
    assert approve(app.test_client(), batch, [], {item_id: "custom@example.com"}).status_code == 303
    assert load_contacts(custom)[0].emails == ("custom@example.com",)
    assert default.read_bytes() == original_default


def test_two_reviewers_cannot_overwrite_each_others_submission(app, enqueue, mail_factory, settings):
    from survey_monitor.config import load_contacts
    mail = mail_factory()
    path = recipient_csv(settings["paths"]["recipients"], [mail])
    batch = enqueue([mail])
    item_id = batch["items"][0]["id"]
    def submit(address):
        with app.test_client() as client:
            return approve(client, batch, [], {item_id: address}).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(submit, ["one@example.com", "two@example.com"]))
    assert sorted(statuses) == [303, 409]
    assert load_contacts(path)[0].emails in {("one@example.com",), ("two@example.com",)}


@pytest.mark.parametrize("host,peer", [("127.0.0.1:8080", "127.0.0.1"), ("192.168.210.3:8080", "10.0.0.143")])
def test_native_browser_save_uses_same_origin_policy_and_needs_no_ses(app, enqueue, mail_factory, settings, host, peer):
    from survey_monitor.config import load_contacts
    mail = mail_factory()
    path = recipient_csv(settings["paths"]["recipients"], [mail])
    settings["ses"]["sender"] = ""
    settings["ses"]["region"] = ""
    batch = enqueue([mail])
    item_id = batch["items"][0]["id"]
    client = app.test_client()
    base = "http://" + host
    page = client.get("/", base_url=base, environ_overrides={"REMOTE_ADDR": peer})
    assert page.status_code == 200
    assert page.headers["Referrer-Policy"] == "same-origin"
    assert '<meta name="referrer" content="same-origin">' in page.get_data(as_text=True)
    # Fetch's native form-POST algorithm serializes Origin as null under the
    # old no-referrer policy. Under same-origin it retains this page's origin.
    browser_origin = "null" if page.headers["Referrer-Policy"] == "no-referrer" else base
    response = client.post(f"/batches/{batch['id']}/send", base_url=base, environ_overrides={"REMOTE_ADDR": peer}, headers={"Origin": browser_origin}, data={"token": batch["token"], "email_" + item_id: "browser-save@example.com"})
    assert response.status_code == 303
    assert load_contacts(path)[0].emails == ("browser-save@example.com",)


def test_null_origin_still_rejected_with_actionable_message_without_writing(app, enqueue, mail_factory, settings):
    mail = mail_factory()
    path = recipient_csv(settings["paths"]["recipients"], [mail])
    original = path.read_bytes()
    batch = enqueue([mail])
    item_id = batch["items"][0]["id"]
    response = app.test_client().post(f"/batches/{batch['id']}/send", headers={"Origin": "null"}, data={"token": batch["token"], "email_" + item_id: "must-not-save@example.com"})
    assert response.status_code == 403
    assert "Bitte die Seite neu laden" in response.get_data(as_text=True)
    assert "keine Adressen gespeichert" in response.get_data(as_text=True)
    assert path.read_bytes() == original


def test_stale_token_has_clear_message_and_does_not_write_addresses(app, enqueue, mail_factory, settings):
    mail = mail_factory()
    path = recipient_csv(settings["paths"]["recipients"], [mail])
    original = path.read_bytes()
    batch = enqueue([mail])
    response = app.test_client().post(f"/batches/{batch['id']}/send", data={"token": "stale", "email_" + batch["items"][0]["id"]: "must-not-save@example.com"})
    assert response.status_code == 403
    assert "aktuelle Liste neu laden" in response.get_data(as_text=True)
    assert path.read_bytes() == original
