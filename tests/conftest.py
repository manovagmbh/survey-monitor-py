from datetime import date
from pathlib import Path

import pytest

from survey_monitor.config import load_mappings
from survey_monitor.models import Contact, Response
from survey_monitor.periods import build_periods


@pytest.fixture
def mappings():
    return load_mappings(Path(__file__).parents[1] / "config" / "mappings.json")


@pytest.fixture
def periods():
    return build_periods("week", date(2026, 11, 11))


@pytest.fixture
def contact():
    return Contact("samon_winter", 262552, "Test Skigebiet", "Liebes Team,", ("client@example.com",))


@pytest.fixture
def response_factory(periods):
    def make(index=1, **overrides):
        values = dict(response_id=index, time_id=1, unit_id=262552, day=periods.current.start, source="wlan")
        values.update(overrides)
        return Response(**values)
    return make
