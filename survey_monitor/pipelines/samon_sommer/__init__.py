"""SAMON_SOMMER shares the winter query with its own calendar and mappings."""

from .. import samon_winter
from ..samon_winter import DEMO_SOURCES, source_value
from ..survey import build_email, fetch_rows, prepare_survey, process_rows

QUERY_PACKAGE = samon_winter.__name__
USES_SURVEY_MAPPINGS = True
SOURCE_MAPPING_FALLBACK = "samon_winter"
DEMO_CONTACT = (262552, "Demo Sommerbetrieb")


def prepare_reminder(rows, context):
    return prepare_survey(rows, context, process_rows=process_rows, build_email=build_email)
