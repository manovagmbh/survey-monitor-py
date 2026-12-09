"""Registered pipeline modules and the context the runner passes to each one."""

from dataclasses import dataclass
from importlib import import_module
from types import ModuleType

from ..models import Contact
from ..periods import Periods

PIPELINES = ("samon_winter", "samon_sommer", "tmona")


def get_pipeline(name: str) -> ModuleType:
    if name not in PIPELINES:
        raise ValueError(f"Unknown pipeline: {name}")
    return import_module(f".{name}", __name__)


@dataclass(frozen=True)
class PipelineContext:
    pipeline: str
    contacts: list[Contact]
    periods: Periods
    mappings: dict
    timezone: str
    db_connection: str
    query_timeout: int
    demo: bool = False

    @property
    def source_ids(self) -> list[int]:
        return list(dict.fromkeys(unit_id for contact in self.contacts for unit_id in contact.source_unit_ids))
