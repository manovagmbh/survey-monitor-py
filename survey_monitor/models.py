from dataclasses import dataclass
from datetime import date
from typing import Any
from pathlib import Path


@dataclass(frozen=True)
class Contact:
    pipeline: str
    unit_id: int | str
    name: str = ""
    greeting: str = "Liebes Team,"
    emails: tuple[str, ...] = ()
    member_unit_ids: tuple[int, ...] = ()

    @property
    def source_unit_ids(self) -> tuple[int, ...]:
        return self.member_unit_ids or (int(self.unit_id),)

    @property
    def is_virtual(self) -> bool:
        return bool(self.member_unit_ids)


@dataclass(frozen=True)
class Response:
    response_id: Any
    time_id: Any
    unit_id: int
    day: date
    source: Any


@dataclass
class MailDraft:
    contact: Contact
    report: dict
    subject: str
    html: str
    plain: str


@dataclass
class PreparedMail(MailDraft):
    path: Path


def is_survey_report(report: dict) -> bool:
    # Saved reports originally used the survey format without an explicit type.
    return report.get("report_type", "survey") == "survey"
