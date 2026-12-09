from dataclasses import replace
from email import policy
from email.parser import BytesParser
from unittest.mock import MagicMock

import boto3
from botocore.config import Config
from botocore.stub import ANY, Stubber
import pytest

from survey_monitor.mailer import DeliveryLedger, SESSettings, create_ses_client, make_message, send_message
from survey_monitor.branding import LOGO_CID, logo_bytes, logo_data_uri


def settings(**kwargs):
    return SESSettings("eu-central-1", "sender@example.com", **kwargs)


def client():
    # Explicit fake credentials prevent any AWS profile or metadata lookup.
    return boto3.client("sesv2", region_name="eu-central-1", aws_access_key_id="testing", aws_secret_access_key="testing", config=Config(retries={"total_max_attempts": 1}))


def test_delivery_ledger_prevents_repeats_and_allows_explicit_retry(tmp_path):
    path = tmp_path / "delivery.sqlite3"
    ledger = DeliveryLedger(path)
    assert ledger.claim("key")
    assert not DeliveryLedger(path).claim("key")
    assert not ledger.claim("key", resend=True)
    ledger.finish("key", "sent")
    assert not ledger.claim("key")
    assert ledger.claim("key", resend=True)
    ledger.finish("key", "uncertain")
    assert not ledger.claim("key")
    assert ledger.claim("key", resend=True)


def test_multipart_message_has_plain_html_and_no_header_injection(contact):
    message = make_message(contact, "Overview\nextra line", "<p>HTML</p>", "Text", settings(reply_to="reply@example.com"))
    assert message.get_body(preferencelist=("plain",)).get_content().strip() == "Text"
    assert "<p>HTML</p>" in message.get_body(preferencelist=("html",)).get_content()
    assert "\n" not in str(message["Subject"])
    assert message["Reply-To"] == "reply@example.com"
    assert str(message["From"]) == "MANOVA <sender@example.com>"


def test_self_contained_preview_logo_becomes_one_inline_email_image(contact):
    preview = f'<img src="{logo_data_uri()}" alt="MANOVA"><img src="{logo_data_uri()}" alt="MANOVA">'
    message = make_message(contact, "Overview", preview, "Text", settings())
    parsed = BytesParser(policy=policy.default).parsebytes(message.as_bytes(policy=policy.SMTP))
    html = parsed.get_body(preferencelist=("html",)).get_content()
    assert html.count(f"cid:{LOGO_CID}") == 2
    assert "data:image" not in html
    images = [part for part in parsed.walk() if part.get_content_type() == "image/png"]
    assert len(images) == 1
    assert images[0]["Content-ID"] == f"<{LOGO_CID}>"
    assert images[0].get_content_disposition() == "inline"
    assert images[0].get_payload(decode=True) == logo_bytes()


def test_ses_api_sends_raw_mime_and_optional_configuration_set(monkeypatch, contact):
    ses = client()
    config = settings(configuration_set="survey-monitor")
    message = make_message(contact, "Subject", "<p>HTML</p>", "Plain", config)
    raw = message.as_bytes(policy=policy.SMTP)
    with Stubber(ses) as stub:
        stub.add_response("send_email", {"MessageId": "ses-message-123"}, {"FromEmailAddress": "sender@example.com", "Destination": {"ToAddresses": list(contact.emails)}, "Content": {"Raw": {"Data": raw}}, "ConfigurationSetName": "survey-monitor"})
        monkeypatch.setattr("survey_monitor.mailer.create_ses_client", lambda _: ses)
        assert send_message(message, contact, config) == "ses-message-123"
        stub.assert_no_pending_responses()


def test_ses_calls_share_a_rate_limit_and_count_each_recipient(tmp_path, monkeypatch, contact):
    path = tmp_path / "delivery.sqlite3"
    first, second = DeliveryLedger(path), DeliveryLedger(path)
    now = 0
    sent_at = []

    def advance(delay):
        nonlocal now
        now += round(delay * 1_000_000_000)

    def send(**request):
        sent_at.append(now)
        return {"MessageId": "accepted"}

    ses = MagicMock()
    ses.send_email.side_effect = send
    monkeypatch.setattr("survey_monitor.mailer.create_ses_client", lambda _: ses)
    monkeypatch.setattr("survey_monitor.mailer.time_ns", lambda: now)
    monkeypatch.setattr("survey_monitor.mailer.sleep", advance)
    group = replace(contact, emails=(*contact.emails, "other@example.com"))
    config = settings()
    for ledger, recipient in [(first, group), (second, contact), (first, contact), (second, contact)]:
        message = make_message(recipient, "Subject", "HTML", "Plain", config)
        send_message(message, recipient, config, wait_for_slot=ledger.wait_for_send_slot)

    assert sent_at == [0, 400_000_000, 600_000_000, 800_000_000]


def test_ses_rejection_propagates_without_an_automatic_resend(monkeypatch, contact):
    from botocore.exceptions import ClientError

    ses = client()
    with Stubber(ses) as stub:
        stub.add_client_error("send_email", service_error_code="MessageRejected", http_status_code=400, expected_params={"FromEmailAddress": "sender@example.com", "Destination": {"ToAddresses": list(contact.emails)}, "Content": {"Raw": {"Data": ANY}}})
        monkeypatch.setattr("survey_monitor.mailer.create_ses_client", lambda _: ses)
        with pytest.raises(ClientError):
            send_message(make_message(contact, "Subject", "HTML", "Plain", settings()), contact, settings())
        stub.assert_no_pending_responses()


def test_ses_does_not_report_success_without_message_id(monkeypatch, contact):
    factory = MagicMock()
    factory.return_value.send_email.return_value = {}
    monkeypatch.setattr("survey_monitor.mailer.create_ses_client", factory)
    with pytest.raises(RuntimeError, match="message ID"):
        send_message(make_message(contact, "Subject", "HTML", "Plain", settings()), contact, settings())


def test_config_credentials_and_client_disable_sdk_retries(monkeypatch):
    config = SESSettings.from_config({"region": "eu-central-1", "sender": "sender@example.com", "aws_access_key_id": "fake-key", "aws_secret_access_key": "fake-secret", "aws_session_token": "fake-token", "timeout_seconds": 15})
    factory = MagicMock()
    monkeypatch.setattr("boto3.Session", factory)
    create_ses_client(config)
    factory.assert_called_once_with(region_name="eu-central-1", aws_access_key_id="fake-key", aws_secret_access_key="fake-secret", aws_session_token="fake-token")
    args = factory.return_value.client.call_args
    assert args.args == ("sesv2",)
    assert args.kwargs["config"].retries["total_max_attempts"] == 1
    assert args.kwargs["config"].read_timeout == 15
    assert "fake-key" not in repr(config) and "fake-secret" not in repr(config) and "fake-token" not in repr(config)


def test_profile_and_default_credential_chain_are_supported(monkeypatch):
    factory = MagicMock()
    monkeypatch.setattr("boto3.Session", factory)
    create_ses_client(settings(profile_name="reports"))
    factory.assert_called_with(region_name="eu-central-1", profile_name="reports")
    create_ses_client(settings())
    factory.assert_called_with(region_name="eu-central-1")


@pytest.mark.parametrize("changes", [{"region": ""}, {"sender": ""}, {"aws_access_key_id": "key"}, {"aws_secret_access_key": "secret"}, {"aws_session_token": "token"}, {"profile_name": "reports", "aws_access_key_id": "key", "aws_secret_access_key": "secret"}, {"sender_name": "Bad\nHeader"}, {"timeout_seconds": 0}])
def test_invalid_ses_configuration_fails_without_network(monkeypatch, changes):
    monkeypatch.delenv("AWS_REGION", raising=False)
    monkeypatch.delenv("AWS_DEFAULT_REGION", raising=False)
    config = {"region": "eu-central-1", "sender": "sender@example.com"}
    config.update(changes)
    with pytest.raises(ValueError):
        SESSettings.from_config(config)
