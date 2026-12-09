"""TMONA: operation = gasbet.unitid; source labels are already readable."""

from ..survey import build_email, fetch_rows, prepare_survey, process_rows

USES_SURVEY_MAPPINGS = True
DEMO_CONTACT = (20258177, "Demo Betrieb")
DEMO_SOURCES = (("print", 51), ("wlan", 30), ("print", 53))


def source_value(row):
    return row["fit"], row["med"]


def prepare_reminder(rows, context):
    return prepare_survey(rows, context, process_rows=process_rows, build_email=build_email)
