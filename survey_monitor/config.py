"""Load contacts and the human-editable codebooks in config/mappings.json."""

import csv
import json
import math
import re
from dataclasses import dataclass
from email.headerregistry import Address
from pathlib import Path
from typing import Any

from .models import Contact
from .pipelines import PIPELINES, get_pipeline

ALL_PIPELINE_CHOICES = ("all", "both")


def canonical(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        number = float(text)
        if math.isfinite(number) and number.is_integer():
            return str(int(number))
    except (TypeError, ValueError, OverflowError):
        pass
    return text


@dataclass(frozen=True)
class FieldMapping:
    labels: dict[str, str]
    missing_values: frozenset[str]
    case_insensitive: bool = False
    seasonal_labels: frozenset[str] = frozenset()

    def key(self, raw: Any) -> str | None:
        if isinstance(raw, tuple):
            fit, med = raw
            fit_code = canonical(fit)
            if fit_code is None:
                return None
            if self.case_insensitive:
                fit_code = fit_code.casefold()
            exact = f"{fit_code}:{canonical(med) or ''}"
            fallback = f"{fit_code}:*"
            for code in (exact, fallback):
                if code in self.missing_values:
                    return None
                if code in self.labels:
                    return code
            return None
        value = canonical(raw)
        if self.case_insensitive and value is not None:
            folded = value.casefold()
            # Match known codes without changing readable names or unknown codes.
            if folded in self.labels or folded in self.missing_values:
                value = folded
        return None if value in self.missing_values else value

    def label(self, raw: Any) -> str | None:
        key = self.key(raw)
        return None if key is None else self.labels.get(key, key)


def load_mappings(path: Path, pipelines=PIPELINES) -> dict[str, dict[str, FieldMapping]]:
    survey_pipelines = {name: get_pipeline(name) for name in pipelines}
    survey_pipelines = {name: module for name, module in survey_pipelines.items() if getattr(module, "USES_SURVEY_MAPPINGS", False)}
    if not survey_pipelines:
        return {}
    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(raw, dict):
        raise ValueError("Mappings must be a JSON object with pipeline keys.")
    result = {}
    for pipeline, module in survey_pipelines.items():
        fallback = getattr(module, "SOURCE_MAPPING_FALLBACK", pipeline)
        fields = raw.get(pipeline, raw.get(fallback))
        if not isinstance(fields, dict):
            raise ValueError(f"Mappings must contain a {pipeline} object.")
        entry = fields.get("source", {})
        if not isinstance(entry, dict):
            raise ValueError(f"Invalid mapping for {pipeline}.source.")
        labels = entry.get("labels", {})
        seasonal = entry.get("seasonal_labels", {})
        missing = entry.get("missing_values", [])
        case_insensitive = entry.get("case_insensitive", False)
        for name, entries in (("labels", labels), ("seasonal_labels", seasonal)):
            if not isinstance(entries, dict) or not all(isinstance(v, str) and v.strip() for v in entries.values()):
                raise ValueError(f"{pipeline}.source.{name} must map codes to nonempty strings.")
        if not isinstance(missing, list):
            raise ValueError(f"Missing values for {pipeline}.source must be a list.")
        if type(case_insensitive) is not bool:
            raise ValueError(f"case_insensitive for {pipeline}.source must be true or false.")

        def mapping_key(raw):
            key = canonical(raw)
            return key.casefold() if case_insensitive and key is not None else key

        source_labels = {mapping_key(k): v for k, v in {**seasonal, **labels}.items()}
        missing_keys = {mapping_key(v) for v in missing}
        seasonal_labels = frozenset(seasonal.values()) - set(labels.values())
        result[pipeline] = {"source": FieldMapping(source_labels, frozenset(missing_keys), case_insensitive, seasonal_labels)}
    return result


def validate_address(value: str) -> str:
    if any(c in value for c in "\r\n"):
        raise ValueError("Email addresses must not contain line breaks.")
    try:
        parsed = Address(addr_spec=value.strip())
        if not parsed.username or not parsed.domain or not value.isascii():
            raise ValueError()
    except (ValueError, IndexError) as exc:
        raise ValueError("Invalid email address in configuration; use plain address@domain format.") from exc
    return parsed.addr_spec


def load_contacts(path: Path) -> list[Contact]:
    contacts = []
    seen = set()
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not {"pipeline", "unit_id", "email"}.issubset(reader.fieldnames or []):
            raise ValueError("Recipient CSV requires pipeline, unit_id, email columns.")
        for row in reader:
            enabled = (row.get("enabled") or "true").strip().lower()
            if enabled not in {"true", "1", "yes", "false", "0", "no"}:
                raise ValueError("Recipient enabled must be true or false.")
            if enabled in {"false", "0", "no"}:
                continue
            pipeline = row["pipeline"].strip().lower()
            if pipeline not in PIPELINES:
                raise ValueError(f"Recipient pipeline must be one of {', '.join(PIPELINES)}.")
            unit_id = int(row["unit_id"])
            if unit_id <= 0 or (pipeline, unit_id) in seen:
                raise ValueError("Recipient unit IDs must be positive and unique per pipeline.")
            seen.add((pipeline, unit_id))
            emails = tuple(dict.fromkeys(validate_address(x.strip()) for x in row["email"].split(";") if x.strip()))
            contacts.append(Contact(pipeline, unit_id, (row.get("name") or "").strip(), (row.get("greeting") or "Liebes Team,").strip(), emails))
    return contacts


def load_virtual_contacts(path: Path) -> list[Contact]:
    if not path.exists():
        return []
    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(raw, dict) or set(raw) != {"virtual_units"} or not isinstance(raw["virtual_units"], list):
        raise ValueError("Virtual-unit JSON requires a virtual_units list.")
    contacts, identities, members = [], set(), set()
    allowed = {"id", "pipeline", "unit_ids", "name", "greeting", "email", "enabled"}
    for entry in raw["virtual_units"]:
        if not isinstance(entry, dict) or set(entry) - allowed:
            raise ValueError("Invalid virtual-unit entry or unknown field.")
        if type(entry.get("enabled", True)) is not bool:
            raise ValueError("Virtual-unit enabled must be true or false.")
        if not entry.get("enabled", True):
            continue
        identifier, pipeline = entry.get("id", ""), entry.get("pipeline")
        if not isinstance(identifier, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}", identifier):
            raise ValueError("Virtual-unit id must use letters, numbers, hyphens or underscores (1–80 characters).")
        if pipeline not in PIPELINES or (pipeline, identifier) in identities:
            raise ValueError("Virtual units need a valid pipeline and a unique id within that pipeline.")
        unit_ids = entry.get("unit_ids")
        if not isinstance(unit_ids, list) or len(unit_ids) < 2 or any(type(value) is not int or value <= 0 for value in unit_ids):
            raise ValueError("Virtual unit_ids must contain at least two positive integers.")
        if len(set(unit_ids)) != len(unit_ids) or any((pipeline, value) in members for value in unit_ids):
            raise ValueError("A source unit may occur only once across enabled virtual units in the same pipeline.")
        if any(not isinstance(entry.get(key, ""), str) for key in ("name", "greeting", "email")):
            raise ValueError("Virtual-unit name, greeting and email must be strings.")
        email = entry.get("email", "").strip()
        contacts.append(Contact(pipeline, f"virtual_{identifier}", entry.get("name", "").strip(), entry.get("greeting", "").strip() or "Liebes Team,", (validate_address(email),) if email else (), tuple(unit_ids)))
        identities.add((pipeline, identifier))
        members.update((pipeline, value) for value in unit_ids)
    return contacts


def combine_contacts(individual: list[Contact], virtual: list[Contact]) -> list[Contact]:
    grouped = {(contact.pipeline, unit_id) for contact in virtual for unit_id in contact.source_unit_ids}
    return [contact for contact in individual if (contact.pipeline, contact.unit_id) not in grouped] + virtual
