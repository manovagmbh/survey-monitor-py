"""SAMON_WINTER: resort = ku0.parentid; source codes are mapped through config/mappings.json."""

from ..survey import build_email, fetch_rows, prepare_survey, process_rows

USES_SURVEY_MAPPINGS = True
DEMO_CONTACT = (262552, "Demo Skigebiet")
DEMO_SOURCES = ("w", "wlan", "qr", "qr_mail", "app")


def source_value(row):
    return row["source"]


def prepare_reminder(rows, context):
    return prepare_survey(rows, context, process_rows=process_rows, build_email=build_email)
