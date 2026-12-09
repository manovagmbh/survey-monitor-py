import argparse
from datetime import datetime
import logging
import os
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

from .config import ALL_PIPELINE_CHOICES, PIPELINES, combine_contacts, load_contacts, load_mappings, load_virtual_contacts
from .database import DataError
from .models import Contact
from .periods import build_periods
from .pipelines import get_pipeline
from .runner import run
from .review_ui import ensure_review_ui, serve_review_ui
from .settings import RETIRED_ANALYSIS_KEYS, load_settings, parse_date, weekday


def parser(settings: dict | None = None) -> argparse.ArgumentParser:
    if settings is None:
        settings, _ = load_settings()
    report, window, paths = (settings[key] for key in ("report", "window", "paths"))
    database = settings["database"]
    result = argparse.ArgumentParser(description="Generate emails for the selected pipelines. Without a mode flag, eligible real mails are sent directly.")
    result.add_argument("--config", type=Path, help="TOML configuration; defaults to config/settings.toml")
    result.add_argument("--pipeline", choices=(*PIPELINES, *ALL_PIPELINE_CHOICES), default=report["pipeline"])
    result.add_argument("--period", choices=("week", "month", "days", "custom"), default=window["period"])
    result.add_argument("--as-of", type=parse_date, help="Anchor date, defaults to today in --timezone")
    result.add_argument("--start", type=parse_date, help="First inclusive date for custom periods")
    result.add_argument("--end", type=parse_date, help="Last inclusive date for custom periods")
    result.add_argument("--window-days", type=int, default=window["size_days"], help="Number of days for week/days windows")
    result.add_argument("--cutoff", type=parse_date, help="Explicit stop date (YYYY-MM-DD or DD.MM.YYYY); overrides week start")
    result.add_argument("--cutoff-inclusive", action=argparse.BooleanOptionalAction, default=window["end_date_inclusive"], help="Include the cutoff date; default: exclusive")
    result.add_argument("--week-start", type=weekday, default=weekday(window["week_start"]), help="Start of week, e.g. monday or Montag")
    result.add_argument("--rolling", action=argparse.BooleanOptionalAction, default=window["rolling"], help="Use a rolling window ending yesterday")
    result.add_argument("--year-alignment", choices=("auto", "calendar", "weekday"), default=window["year_alignment"])
    result.add_argument("--timezone", default=os.getenv("REPORT_TIMEZONE") or report["timezone"])
    units = result.add_mutually_exclusive_group()
    units.add_argument("--unit-id", type=int, action="append", help="Repeat to select physical units; requires a single pipeline")
    units.add_argument("--virtual-unit", action="append", help="Repeat to select configured virtual-unit IDs; requires a single pipeline")
    result.add_argument("--recipients", type=Path, default=paths["recipients"])
    result.add_argument("--virtual-units", type=Path, default=paths["virtual_units"])
    result.add_argument("--mappings", type=Path, default=paths["mappings"])
    result.add_argument("--output", type=Path, default=paths["output"])
    result.add_argument("--state", type=Path, default=paths["state"] or None, help="Persistent delivery ledger")
    result.add_argument("--log-dir", type=Path, default=paths["logs"] or None, help="Run log directory; defaults to OUTPUT/logs")
    result.add_argument("--review-queue", type=Path, default=paths["review_queue"] or None, help="Shared approval queue; defaults to OUTPUT/state/review_queue.sqlite3")
    result.add_argument("--ui-host", default=settings["review_ui"]["host"], help="UI bind address; default: loopback, set your private LAN IP for network access")
    result.add_argument("--ui-port", type=int, default=settings["review_ui"]["port"])
    result.add_argument("--env-file", type=Path, default=Path(".env"))
    result.add_argument("--db-connection", choices=("zeitauswahl", "reader"), default=database["connection"])
    result.add_argument("--query-timeout", type=int, default=database["query_timeout"])
    # Existing scheduled commands can still pass retired analysis options.
    for key in sorted(RETIRED_ANALYSIS_KEYS):
        result.add_argument("--" + key.replace("_", "-"), help=argparse.SUPPRESS)
    result.add_argument("--unweighted", action=argparse.BooleanOptionalAction, help=argparse.SUPPRESS)
    result.add_argument("--demo", action="store_true", help="Use synthetic data; no database or Amazon SES access")
    delivery = result.add_mutually_exclusive_group()
    delivery.add_argument("--dry-run", "--dry_run", action="store_true", help="Only save previews; no approval queue or Amazon SES access")
    delivery.add_argument("--send", action="store_true", help="Deliver eligible real reports directly (also the default without a mode flag)")
    delivery.add_argument("--manual-check-ui", action="store_true", help="Queue reports for browser approval; start UI if no existing service is found")
    delivery.add_argument("--serve-review-ui", action="store_true", help="Run the persistent approval web service only; no database query")
    result.add_argument("--resend", action="store_true", help="Explicitly retry sent/uncertain reports")
    return result


def select_contacts(args) -> list[Contact]:
    selection = args.pipeline
    if isinstance(selection, list):
        pipelines = selection
    else:
        pipelines = PIPELINES if selection in ALL_PIPELINE_CHOICES else (selection,)
    if (args.unit_id or args.virtual_unit) and len(pipelines) != 1:
        raise ValueError("--unit-id / --virtual-unit require a single pipeline.")
    if args.unit_id and any(value <= 0 for value in args.unit_id):
        raise ValueError("Unit IDs must be positive.")
    if not pipelines:
        return []
    virtual = load_virtual_contacts(args.virtual_units)
    if args.recipients.exists():
        contacts = load_contacts(args.recipients)
    elif args.demo or virtual or (args.unit_id and not args.send):
        contacts = []
    else:
        raise ValueError("Recipient CSV not found. Copy config/recipients.example.csv to config/recipients.csv, or use --unit-id with a single pipeline for a dry run.")
    contacts = [contact for contact in combine_contacts(contacts, virtual) if contact.pipeline in pipelines]
    if args.unit_id:
        existing = {contact.unit_id: contact for contact in contacts if not contact.is_virtual}
        selected = []
        for unit_id in dict.fromkeys(args.unit_id):
            if args.send and unit_id not in existing:
                raise ValueError(f"Unit {unit_id} has no enabled individual recipient mapping; grouped units use --virtual-unit.")
            selected.append(existing.get(unit_id, Contact(pipelines[0], unit_id)))
        contacts = selected
    elif args.virtual_unit:
        existing = {contact.unit_id: contact for contact in contacts if contact.is_virtual}
        requested = [identifier if identifier in existing else f"virtual_{identifier}" for identifier in dict.fromkeys(args.virtual_unit)]
        if any(identifier not in existing for identifier in requested):
            raise ValueError("A selected virtual unit has no enabled configuration.")
        contacts = [existing[identifier] for identifier in requested]
    elif args.demo and not contacts:
        for pipeline in pipelines:
            example = getattr(get_pipeline(pipeline), "DEMO_CONTACT", None)
            if example is not None:
                contacts.append(Contact(pipeline, *example))
    return contacts


def main(argv=None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    preliminary = argparse.ArgumentParser(add_help=False)
    preliminary.add_argument("--config", type=Path)
    preliminary.add_argument("--env-file", type=Path, default=Path(".env"))
    env_args, _ = preliminary.parse_known_args(argv)
    try:
        settings, config_path = load_settings(env_args.config)
        load_dotenv(env_args.env_file, override=False, encoding="utf-8-sig")
        args = parser(settings).parse_args(argv)
        if args.demo and args.send:
            raise ValueError("--demo cannot be combined with --send.")
        args.send = args.send or not (args.dry_run or args.manual_check_ui or args.serve_review_ui or args.demo)
        if args.resend and (args.demo or not (args.send or args.manual_check_ui)):
            raise ValueError("--resend requires direct delivery or --manual-check-ui, without --demo.")
        if not 1 <= args.ui_port <= 65535:
            raise ValueError("--ui-port must be between 1 and 65535.")
        settings["review_ui"].update(host=args.ui_host, port=args.ui_port)
        queue_path = args.review_queue or args.output / "state/review_queue.sqlite3"
        if args.serve_review_ui:
            if args.demo:
                raise ValueError("--serve-review-ui does not generate demo reports; use --demo --manual-check-ui.")
            serve_review_ui(settings, config_path=config_path if config_path.exists() else None, queue_path=queue_path)
            return 0
        if args.query_timeout < 1:
            raise ValueError("--query-timeout must be positive.")
        os.environ.setdefault("PGCONNECT_TIMEOUT", "15")
        zone = ZoneInfo(args.timezone)
        cutoff = args.cutoff
        if cutoff is None and args.period != "custom" and settings["window"]["end_date"]:
            cutoff = parse_date(settings["window"]["end_date"])
        periods = build_periods(
            args.period, args.as_of or datetime.now(zone).date(), rolling=args.rolling,
            start=args.start, end=args.end, year_alignment=args.year_alignment,
            window_days=args.window_days, cutoff=cutoff,
            cutoff_inclusive=args.cutoff_inclusive, week_start=args.week_start,
        )
        logging.getLogger(__name__).info("Configuration: %s; report period: %s (exclusive stop: %s)", config_path, periods.current.label, periods.current.stop)
        contacts = select_contacts(args)
        if args.pipeline == []:
            logging.getLogger(__name__).info("No pipelines configured for this schedule. Skipping report generation and delivery.")
            return 0
        mappings = load_mappings(args.mappings, {contact.pipeline for contact in contacts})
        code = run(contacts, periods, mappings, output=args.output, timezone=args.timezone, dry_run=args.dry_run or (args.demo and not args.manual_check_ui), demo=args.demo, db_connection=args.db_connection, query_timeout=args.query_timeout, state_path=args.state or args.output / "state" / "deliveries.sqlite3", resend=args.resend, ses_config=settings["ses"], log_dir=args.log_dir, manual_check_ui=args.manual_check_ui, review_queue_path=queue_path, recipients_path=args.recipients, virtual_units_path=args.virtual_units)
        if code == 0 and args.manual_check_ui:
            ensure_review_ui(settings, config_path=config_path if config_path.exists() else None, queue_path=queue_path)
        return code
    except (ValueError, OSError, DataError, KeyError) as exc:
        logging.error("%s", exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
