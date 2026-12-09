"""A persistent, per-run log and an outcome for every selected report target."""

from collections import Counter
from datetime import datetime
import json
import logging
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

from .models import Contact, is_survey_report
from .periods import Periods

LOGGER = logging.getLogger("survey_monitor")


class ReportTimeFormatter(logging.Formatter):
    def __init__(self, timezone: ZoneInfo):
        super().__init__("%(asctime)s | %(levelname)s | %(message)s")
        self.timezone = timezone

    def formatTime(self, record, datefmt=None):
        return datetime.fromtimestamp(record.created, self.timezone).isoformat(timespec="seconds")


class RunAudit:
    def __init__(self, contacts: list[Contact], periods: Periods, *, output: Path, timezone: str, dry_run: bool, log_dir: Path | None = None, mode: str | None = None):
        self.zone = ZoneInfo(timezone)
        self.started = datetime.now(self.zone)
        self.run_id = f"{self.started:%Y-%m-%d_%H-%M-%S_%f}_{uuid4().hex[:8]}"
        self.mode = mode or ("DRY_RUN" if dry_run else "SEND")
        self.periods = periods
        self.exit_code = None
        directory = log_dir if log_dir is not None else output / "logs"
        self.log_path = directory / f"{self.run_id}.log"
        self.json_path = directory / f"{self.run_id}.json"
        self.results = {
            (contact.pipeline, contact.unit_id): {
                "pipeline": contact.pipeline, "unit_id": contact.unit_id,
                "name": " ".join((contact.name or f"Betrieb {contact.unit_id}").splitlines()),
                "source_unit_ids": list(contact.source_unit_ids),
                "status": "PENDING", "reason": "",
                "current_count": None, "previous_count": None, "year_count": None,
                "preview_path": None,
                "provider_message_id": None,
            }
            for contact in contacts
        }

    def __enter__(self):
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self.handler = logging.FileHandler(self.log_path, encoding="utf-8")
        self.handler.setFormatter(ReportTimeFormatter(self.zone))
        self.previous_level = LOGGER.level
        LOGGER.setLevel(logging.INFO)
        LOGGER.addHandler(self.handler)
        LOGGER.info("RUN %s | mode=%s | Zeitraum=%s", self.run_id, self.mode, self.periods.current.label)
        LOGGER.info("Logfile: %s", self.log_path)
        return self

    def prepared(self, contact: Contact, report: dict, path: Path):
        entry = self.results[(contact.pipeline, contact.unit_id)]
        if is_survey_report(report):
            entry.update({f"{key}_count": report["stats"][key]["count"] for key in ("current", "previous", "year")})
        entry["preview_path"] = str(path)

    def outcome(self, contact: Contact, status: str, reason: str, message_id: str | None = None):
        self.results[(contact.pipeline, contact.unit_id)].update(status=status, reason=" ".join(reason.splitlines()), provider_message_id=message_id)

    def __exit__(self, exception_type, exception, traceback):
        try:
            code = 1 if exception_type else (self.exit_code if self.exit_code is not None else 1)
            for entry in self.results.values():
                if entry["status"] == "PENDING":
                    entry.update(status="NOT_SENT_RUN_FAILED", reason=f"Lauf abgebrochen ({exception_type.__name__ if exception_type else 'unvollstaendig'}); keine E-Mail fuer diese Einheit versendet.")
            counts = dict(sorted(Counter(entry["status"] for entry in self.results.values()).items()))
            LOGGER.info("VERSANDUEBERSICHT | mode=%s | exit_code=%s | %s", self.mode, code, ", ".join(f"{status}={count}" for status, count in counts.items()) or "Keine Einheiten ausgewaehlt")
            if self.mode == "DRY_RUN":
                LOGGER.info("DRY_RUN: Es wurde keine E-Mail versendet. Amazon SES-Einstellungen wurden nicht geprueft.")
            for entry in self.results.values():
                LOGGER.info(
                    "ERGEBNIS | %s | %s | %s | %s | Quell-IDs=%s | aktuell=%s, Vorperiode=%s, Vorjahr=%s | %s",
                    entry["status"], entry["pipeline"].upper(), entry["unit_id"], entry["name"],
                    ",".join(str(value) for value in entry["source_unit_ids"]),
                    entry["current_count"], entry["previous_count"], entry["year_count"], entry["reason"],
                )
            summary = {
                "run_id": self.run_id, "mode": self.mode, "exit_code": code,
                "started_at": self.started.isoformat(), "finished_at": datetime.now(self.zone).isoformat(),
                "periods": {key: {"start": window.start.isoformat(), "end": window.end.isoformat()} for key, window in self.periods.items()},
                "counts": counts, "results": list(self.results.values()),
            }
            self.json_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
            LOGGER.info("Ergebnisdatei: %s", self.json_path)
        finally:
            LOGGER.removeHandler(self.handler)
            self.handler.close()
            LOGGER.setLevel(self.previous_level)
        return False
