"""Deterministic synthetic data for previews and deployment smoke checks."""

from datetime import timedelta

from .models import Contact, Response
from .periods import Periods
from .pipelines import get_pipeline


def demo_responses(pipeline: str, contacts: list[Contact], periods: Periods) -> list[Response]:
    responses = []
    unit_ids = dict.fromkeys(unit_id for contact in contacts for unit_id in contact.source_unit_ids)
    report_windows = periods.report_items(pipeline)
    short_windows = [window for _, window in periods.items()]
    sources = get_pipeline(pipeline).DEMO_SOURCES
    for unit_id in unit_ids:
        for key, window in report_windows:
            size = {"current": 84, "previous": 63, "year": 70, "season": 40, "season_year": 70}[key]
            if key in {"season", "season_year"}:
                # Add season history outside the shorter windows so their counts stay stable.
                days = (window.start + timedelta(days=i) for i in range((window.stop - window.start).days))
                extra_day = next((day for day in days if not any(short.contains(day) for short in short_windows)), None)
                if extra_day is None:
                    continue
            else:
                extra_day = None
            for i in range(size):
                responses.append(Response(
                    f"demo-{unit_id}-{key}-{i}", 0, unit_id,
                    extra_day or window.start + (window.stop - window.start) * (i % 7) // 7,
                    sources[i % len(sources)],
                ))
    return responses
