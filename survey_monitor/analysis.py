"""Response counts and unweighted survey source comparisons."""

from collections import Counter

from .config import FieldMapping
from .models import Contact, Response
from .periods import Periods

MISSING = "Keine Angabe"


def percent_change(current: float | None, baseline: float | None) -> float | None:
    if current is None or baseline is None or baseline == 0:
        return None
    return 100 * (current - baseline) / abs(baseline)


def de_number(value: float, digits: int = 1, signed: bool = False) -> str:
    return format(value, f"{'+' if signed else ''},.{digits}f").replace(",", "_").replace(".", ",").replace("_", ".")


def count_changes(stats: dict) -> dict:
    changes = {
        f"change_{key}_percent": percent_change(stats["current"]["count"], stats[key]["count"])
        for key in ("previous", "year")
    }
    season, season_year = stats.get("season"), stats.get("season_year")
    if season is None or season_year is None:
        changes.update(change_season_count=None, change_season_percent=None)
    else:
        changes.update(
            change_season_count=season["count"] - season_year["count"],
            change_season_percent=percent_change(season["count"], season_year["count"]),
        )
    return changes


def summarize(responses: list[Response], mappings: dict[str, FieldMapping]) -> dict:
    source_mapping = mappings["source"]
    total = len(responses)
    counts = dict.fromkeys(
        (label for code, label in source_mapping.labels.items()
         if code not in source_mapping.missing_values and label not in source_mapping.seasonal_labels), 0,
    )
    counts.update(Counter(source_mapping.label(row.source) or MISSING for row in responses))
    distribution = {
        label: {"count": count, "weight": float(count), "share": 100 * count / total if total else None}
        for label, count in counts.items()
    }
    return {"count": total, "source": {"distribution": distribution, "distribution_count": total}}


def comparison_rows(stats: dict) -> list[dict]:
    labels = set().union(*(summary["source"]["distribution"] for summary in stats.values()))
    rows = []
    for label in labels:
        row = {"label": label}
        for period, summary in stats.items():
            # A zero within a nonempty period is different from no observations.
            fallback = {"count": 0, "weight": 0.0, "share": 0.0 if summary["count"] else None}
            row[period] = summary["source"]["distribution"].get(label, fallback)
        row["change_previous_pp"] = share_difference(row["current"], row["previous"])
        row["change_year_pp"] = share_difference(row["current"], row["year"])
        row.update(count_changes(row))
        rows.append(row)
    return sorted(rows, key=lambda row: (-row["current"]["count"], -row["year"]["count"], row["label"]))


def share_difference(current: dict, baseline: dict) -> float | None:
    if current["share"] is None or baseline["share"] is None:
        return None
    return current["share"] - baseline["share"]


def data_warnings(stats: dict) -> list[str]:
    titles = {
        "current": "Aktueller Zeitraum", "previous": "Vorperiode", "year": "Vorjahreszeitraum",
        "season": "Saison bis jetzt", "season_year": "Vorjahressaison bis zum gleichen Datum",
    }
    return [f"{titles[key]}: Keine Antworten verfügbar." for key, summary in stats.items() if summary["count"] == 0]


def build_report(contact: Contact, responses: list[Response], periods: Periods, mappings: dict[str, FieldMapping]) -> dict:
    source_ids = set(contact.source_unit_ids)
    windows = periods.report_items(contact.pipeline)
    stats = {
        key: summarize([row for row in responses if row.unit_id in source_ids and window.contains(row.day)], mappings)
        for key, window in windows
    }
    seasonal_labels = mappings["source"].seasonal_labels
    sources = [
        row for row in comparison_rows(stats)
        if row["label"] not in seasonal_labels or row["season"]["count"] or row["season_year"]["count"]
    ]
    return {
        "pipeline": contact.pipeline, "unit_id": contact.unit_id, "name": contact.name or f"Betrieb {contact.unit_id}",
        "mail_name": contact.name or "Ihr Betrieb",
        "source_unit_ids": list(contact.source_unit_ids), "virtual_unit": contact.is_virtual,
        "greeting": contact.greeting,
        "periods": {key: {"start": window.start.isoformat(), "end": window.end.isoformat(), "label": window.label} for key, window in windows},
        "period_kind": periods.kind, "year_alignment": periods.year_alignment,
        "stats": stats, "changes": count_changes(stats), "distributions": {"source": sources}, "warnings": data_warnings(stats),
    }
