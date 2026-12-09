from datetime import date

import pytest

from survey_monitor.cli import main
from survey_monitor.settings import load_settings, parse_date, weekday


def test_partial_settings_resolve_paths_relative_to_config_file(tmp_path):
    path = tmp_path / "settings.toml"
    path.write_text('[window]\nsize_days = 14\nend_date = "08.01.2026"\n[paths]\noutput = "results"\nlogs = "runlogs"\n', encoding="utf-8")
    settings, actual = load_settings(path)
    assert actual == path
    assert settings["window"]["size_days"] == 14
    assert settings["window"]["week_start"] == "monday"
    assert settings["paths"]["output"] == tmp_path / "results"
    assert settings["paths"]["recipients"] == tmp_path / "recipients.csv"
    assert settings["paths"]["logs"] == tmp_path / "runlogs"


def test_schedule_inherits_settings_and_resolves_paths_from_each_file(tmp_path):
    base = tmp_path / "settings.toml"
    base.write_text(
        '[report]\npipeline=["samon_winter", "tmona"]\n'
        '[paths]\nrecipients="shared-recipients.csv"\n'
        '[ses]\nregion="eu-central-1"\n',
        encoding="utf-8",
    )
    schedule = tmp_path / "schedules" / "daily.toml"
    schedule.parent.mkdir()
    schedule.write_text(
        'extends="../settings.toml"\n[report]\npipeline=[]\n'
        '[window]\nperiod="days"\nsize_days=1\n[paths]\nlogs="daily-logs"\n',
        encoding="utf-8",
    )
    settings, actual = load_settings(schedule)
    assert actual == schedule
    assert settings["report"]["pipeline"] == []
    assert settings["window"]["period"] == "days"
    assert settings["ses"]["region"] == "eu-central-1"
    assert settings["paths"]["recipients"] == tmp_path / "shared-recipients.csv"
    assert settings["paths"]["logs"] == schedule.parent / "daily-logs"


def test_config_cannot_extend_itself(tmp_path):
    path = tmp_path / "settings.toml"
    path.write_text('extends="settings.toml"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="extends cycle"):
        load_settings(path)


@pytest.mark.parametrize("value", [
    '[window]\nsize_day = 7',
    '[window]\nsize_days = "7"',
    '[window]\nsize_days = true',
    '[window]\nsize_days = 0',
    '[window]\nend_date = "31.02.2026"',
    '[ses]\npassword = "secret"',
    '[window]\nweek_start = "invalid"',
    '[unknown]\nkey = 1',
    '[report]\npipeline = ["mock_daily"]',
    '[report]\npipeline = ["all"]',
    '[report]\npipeline = ["tmona", "tmona"]',
])
def test_invalid_settings_fail_clearly(tmp_path, value):
    path = tmp_path / "settings.toml"
    path.write_text(value, encoding="utf-8")
    with pytest.raises(ValueError):
        load_settings(path)


def test_explicit_missing_config_fails(tmp_path):
    with pytest.raises(ValueError, match="not found"):
        load_settings(tmp_path / "missing.toml")


def test_toml_with_windows_utf8_bom(tmp_path):
    path = tmp_path / "settings.toml"
    path.write_text('[window]\nsize_days = 14\n', encoding="utf-8-sig")
    assert load_settings(path)[0]["window"]["size_days"] == 14


def test_ses_credentials_are_supported_in_local_toml(tmp_path):
    from survey_monitor.mailer import SESSettings

    path = tmp_path / "settings.toml"
    path.write_text('[ses]\nregion="eu-central-1"\nsender="sender@example.com"\naws_access_key_id="fake-access"\naws_secret_access_key="fake-secret"\n', encoding="utf-8")
    config = SESSettings.from_config(load_settings(path)[0]["ses"])
    assert config.aws_access_key_id == "fake-access"
    assert config.aws_secret_access_key == "fake-secret"
    assert "fake-secret" not in repr(config)


def test_ses_secret_reference_uses_the_cli_env_file(tmp_path, monkeypatch):
    from survey_monitor.mailer import SESSettings

    path = tmp_path / "settings.toml"
    path.write_text('[ses]\nregion="eu-central-1"\nsender="sender@example.com"\naws_access_key_id="fake-access"\naws_secret_access_key="AMAZON_SES_KEY"\n', encoding="utf-8")
    env_path = tmp_path / "ses.env"
    env_path.write_text("AMAZON_SES_KEY=fake-secret\n", encoding="utf-8-sig")
    monkeypatch.delenv("AMAZON_SES_KEY", raising=False)
    with pytest.raises(ValueError, match="AMAZON_SES_KEY"):
        SESSettings.from_config(load_settings(path)[0]["ses"])

    def serve(settings, **kwargs):
        config = SESSettings.from_config(settings["ses"])
        assert config.aws_secret_access_key == "fake-secret"
        assert config.reply_to == "support@manova.at"

    monkeypatch.setattr("survey_monitor.cli.serve_review_ui", serve)
    try:
        assert main(["--config", str(path), "--env-file", str(env_path), "--serve-review-ui"]) == 0
    finally:
        monkeypatch.delenv("AMAZON_SES_KEY", raising=False)


@pytest.mark.parametrize("value", ["08.01.2026", "2026-01-08", date(2026, 1, 8)])
def test_german_and_iso_dates(value):
    assert parse_date(value) == date(2026, 1, 8)


def test_german_weekdays():
    assert weekday("Sonntag") == 6
    assert weekday("monday") == 0


def test_cli_uses_config_and_overrides_its_window(tmp_path, monkeypatch):
    from pathlib import Path
    from unittest.mock import MagicMock

    mappings = Path(__file__).parents[1] / "config" / "mappings.json"
    (tmp_path / "mappings.json").write_text(mappings.read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "recipients.csv").write_text("pipeline,unit_id,email\nsamon_winter,123,client@example.com\n", encoding="utf-8")
    path = tmp_path / "settings.toml"
    path.write_text(
        '[report]\npipeline="samon_winter"\nweighted=true\n'
        '[analysis]\nmean_change_percent=10.0\ncountry_change_pp=5.0\nmin_responses=30\nmin_country_count=5\n'
        '[window]\nend_date="08.01.2026"\nweek_start="sunday"\n[ses]\nregion="eu-central-1"\nsender="sender@example.com"\n',
        encoding="utf-8",
    )
    runner = MagicMock(return_value=0)
    monkeypatch.setattr("survey_monitor.cli.run", runner)
    assert main(["--config", str(path), "--dry-run", "--min-responses", "30", "--unweighted"]) == 0
    periods = runner.call_args.args[1]
    assert (periods.current.start, periods.current.stop) == (date(2026, 1, 1), date(2026, 1, 8))
    assert runner.call_args.kwargs["ses_config"]["region"] == "eu-central-1"
    assert main(["--config", str(path), "--cutoff", "15.02.2026", "--window-days", "14", "--dry-run"]) == 0
    periods = runner.call_args.args[1]
    assert (periods.current.start, periods.current.stop) == (date(2026, 2, 1), date(2026, 2, 15))


def test_cli_filters_recipients_by_configured_pipeline_list(tmp_path, monkeypatch):
    from unittest.mock import MagicMock

    path = tmp_path / "settings.toml"
    path.write_text('[report]\npipeline=["samon_winter", "tmona"]\n', encoding="utf-8")
    (tmp_path / "recipients.csv").write_text(
        "pipeline,unit_id,email\nsamon_winter,1,winter@example.com\n"
        "samon_sommer,2,summer@example.com\ntmona,3,tmona@example.com\n",
        encoding="utf-8",
    )
    runner = MagicMock(return_value=0)
    monkeypatch.setattr("survey_monitor.cli.load_mappings", lambda path, pipelines: {})
    monkeypatch.setattr("survey_monitor.cli.run", runner)

    args = ["--config", str(path), "--dry-run"]
    assert main(args) == 0
    assert [contact.pipeline for contact in runner.call_args.args[0]] == ["samon_winter", "tmona"]
    assert main([*args, "--pipeline", "samon_sommer"]) == 0
    assert [contact.pipeline for contact in runner.call_args.args[0]] == ["samon_sommer"]


def test_empty_pipeline_list_skips_run_without_recipient_or_mapping_files(tmp_path, monkeypatch):
    from unittest.mock import MagicMock

    path = tmp_path / "settings.toml"
    path.write_text('[report]\npipeline=[]\n', encoding="utf-8")
    runner = MagicMock()
    monkeypatch.setattr("survey_monitor.cli.run", runner)

    assert main(["--config", str(path), "--send"]) == 0
    runner.assert_not_called()
