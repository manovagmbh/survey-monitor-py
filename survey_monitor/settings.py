"""Central TOML configuration. Relative paths resolve from the config directory."""

from copy import deepcopy
from datetime import date, datetime
from pathlib import Path
import tomllib
from ipaddress import ip_network

from .config import ALL_PIPELINE_CHOICES, PIPELINES

DEFAULTS = {
    "report": {"pipeline": "all", "timezone": "Europe/Vienna"},
    "window": {"period": "week", "size_days": 7, "end_date": "", "end_date_inclusive": False, "week_start": "monday", "rolling": False, "year_alignment": "auto"},
    "paths": {"recipients": "recipients.csv", "virtual_units": "virtual_units.json", "mappings": "mappings.json", "output": "../output", "state": "", "logs": "", "review_queue": ""},
    "database": {"connection": "zeitauswahl", "query_timeout": 120},
    "ses": {"region": "", "sender": "", "sender_name": "MANOVA", "reply_to": "", "configuration_set": "", "profile_name": "", "aws_access_key_id": "", "aws_secret_access_key": "", "aws_session_token": "", "timeout_seconds": 30},
    "review_ui": {"host": "127.0.0.1", "port": 8080, "service_url": "", "username": "reviewer", "password": "", "allowed_hosts": ["localhost", "review-ui"], "allowed_networks": ["127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "::1/128", "fc00::/7", "fe80::/10"]},
}
RETIRED_ANALYSIS_KEYS = {"mean_change_percent", "country_change_pp", "min_responses", "min_country_count"}
WEEKDAYS = {name: i for i, name in enumerate(("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"))}
WEEKDAYS.update({name: i for i, name in enumerate(("montag", "dienstag", "mittwoch", "donnerstag", "freitag", "samstag", "sonntag"))})


def parse_date(value) -> date:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    for pattern in ("%Y-%m-%d", "%d.%m.%Y"):
        try:
            return datetime.strptime(str(value), pattern).date()
        except ValueError:
            pass
    raise ValueError("Dates must use YYYY-MM-DD or DD.MM.YYYY.")


def weekday(value: str) -> int:
    try:
        return WEEKDAYS[value.strip().lower()]
    except (KeyError, AttributeError):
        raise ValueError("week_start must be a weekday, e.g. monday / Montag.") from None


def _settings_layers(path: Path, ancestors: tuple[Path, ...] = ()):
    if path in ancestors:
        raise ValueError(f"Configuration extends cycle: {path}")
    if not path.exists():
        raise ValueError(f"Configuration file not found: {path}")
    supplied = tomllib.loads(path.read_text(encoding="utf-8-sig"))
    if "extends" in supplied:
        parent = supplied.pop("extends")
        if not isinstance(parent, str) or not parent.strip():
            raise ValueError("extends must be a nonempty TOML path.")
        yield from _settings_layers((path.parent / parent).resolve(), (*ancestors, path))
    yield path, supplied


def load_settings(path: Path | None = None) -> tuple[dict, Path]:
    explicit = path is not None
    path = (path or Path("config/settings.toml")).resolve()
    settings = deepcopy(DEFAULTS)
    layers = _settings_layers(path) if explicit or path.exists() else ()
    for source, supplied in layers:
        for section, entries in supplied.items():
            # Accept existing configurations without using the retired options.
            if section == "analysis" and isinstance(entries, dict) and entries.keys() <= RETIRED_ANALYSIS_KEYS:
                continue
            if section not in settings or not isinstance(entries, dict):
                raise ValueError(f"Unknown or invalid settings section: {section}")
            for key, value in entries.items():
                if section == "report" and key == "weighted":
                    continue
                if key not in settings[section]:
                    raise ValueError(f"Unknown setting: {section}.{key}")
                expected = type(settings[section][key])
                valid = (isinstance(value, (int, float)) and not isinstance(value, bool)) if expected is float else type(value) is expected
                if section == "report" and key == "pipeline":
                    valid = isinstance(value, (str, list))
                if section == "window" and key == "end_date" and isinstance(value, date) and not isinstance(value, datetime):
                    valid = True
                if not valid:
                    raise ValueError(f"Invalid type for {section}.{key}.")
                if section == "paths" and value:
                    value = str((source.parent / value).resolve())
                settings[section][key] = value
    pipeline = settings["report"]["pipeline"]
    if isinstance(pipeline, list):
        if any(name not in PIPELINES for name in pipeline) or len(set(pipeline)) != len(pipeline):
            raise ValueError(f"report.pipeline list must contain distinct names from {', '.join(PIPELINES)}.")
    elif pipeline not in (*PIPELINES, *ALL_PIPELINE_CHOICES):
        raise ValueError(f"report.pipeline must be one of {', '.join((*PIPELINES, *ALL_PIPELINE_CHOICES))}.")
    if settings["window"]["period"] not in {"week", "month", "days"}:
        raise ValueError("window.period must be week, month or days; use CLI --start/--end for custom ranges.")
    if settings["window"]["year_alignment"] not in {"auto", "calendar", "weekday"}:
        raise ValueError("Invalid window.year_alignment.")
    if settings["window"]["size_days"] < 1 or settings["database"]["query_timeout"] < 1:
        raise ValueError("Window size and query timeout must be positive.")
    weekday(settings["window"]["week_start"])
    if settings["window"]["end_date"]:
        parse_date(settings["window"]["end_date"])
    if settings["database"]["connection"] not in {"zeitauswahl", "reader"}:
        raise ValueError("database.connection must be zeitauswahl or reader.")
    ui = settings["review_ui"]
    if not 1 <= ui["port"] <= 65535:
        raise ValueError("review_ui.port must be between 1 and 65535.")
    if not ui["allowed_networks"] or not all(isinstance(value, str) for value in ui["allowed_networks"]):
        raise ValueError("review_ui.allowed_networks must contain local network CIDRs.")
    private_ranges = [ip_network(value) for value in DEFAULTS["review_ui"]["allowed_networks"]]
    for value in ui["allowed_networks"]:
        network = ip_network(value, strict=False)
        if not any(network.version == private.version and network.subnet_of(private) for private in private_ranges):
            raise ValueError("The review UI permits only loopback and private LAN networks.")
    if not all(isinstance(value, str) for value in ui["allowed_hosts"]):
        raise ValueError("review_ui.allowed_hosts must contain hostnames.")
    for key, value in settings["paths"].items():
        if value:
            settings["paths"][key] = (path.parent / value).resolve()
        elif key not in {"state", "logs", "review_queue"}:
            raise ValueError(f"paths.{key} must not be empty.")
    return settings, path
