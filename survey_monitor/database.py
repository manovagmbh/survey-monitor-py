"""Shared, read-only database extraction using the project's existing connection helpers."""

from datetime import date, datetime
from importlib.resources import files
from zoneinfo import ZoneInfo

from sqlalchemy import bindparam, create_engine, text
from sqlalchemy.pool import StaticPool

from .models import Response
from .periods import Periods
from .pipelines import get_pipeline


class DataError(RuntimeError):
    pass


def load_query(package: str):
    query = files(package).joinpath("query.sql").read_text(encoding="utf-8")
    return text(query).bindparams(bindparam("unit_ids", expanding=True))


def query_for(pipeline: str):
    module = get_pipeline(pipeline)
    return load_query(getattr(module, "QUERY_PACKAGE", module.__name__))


def normalize(rows, timezone: str, *, pipeline: str = "samon_winter") -> list[Response]:
    result = []
    seen = set()
    zone = ZoneInfo(timezone)
    source_value = get_pipeline(pipeline).source_value
    for row in rows:
        stamp = row["answered_at"]
        if isinstance(stamp, datetime):
            day = stamp.astimezone(zone).date() if stamp.tzinfo else stamp.date()
        elif isinstance(stamp, date):
            day = stamp
        else:
            raise DataError("my_datum must be a SQL date or timestamp.")
        unit_id = int(row["resort_id"])
        identity = (unit_id, row["response_id"], row["time_id"])
        if identity in seen:
            raise DataError("Duplicate response/time IDs after joins; check database view cardinality before sending.")
        if row["response_id"] is None or row["time_id"] is None:
            raise DataError("A response is missing its unitid or timeid.")
        seen.add(identity)
        result.append(Response(row["response_id"], row["time_id"], unit_id, day, source_value(row)))
    return result


def fetch_responses(pipeline: str, unit_ids: list[int], periods: Periods, *, timezone: str, connection: str = "zeitauswahl", timeout: int = 120) -> list[Response]:
    """Fetch and normalize the survey response batch for all comparison windows."""
    if not unit_ids:
        return []
    params = {"unit_ids": unit_ids}
    for key, window in periods.report_items(pipeline):
        params[f"{key}_start"] = window.start
        params[f"{key}_stop"] = window.stop
    return execute_query(
        pipeline, query_for(pipeline), params, timezone=timezone, connection=connection, timeout=timeout,
        consume=lambda rows: normalize(rows, timezone, pipeline=pipeline),
    )


def execute_query(pipeline: str, query, params: dict, *, timezone: str, connection: str, timeout: int, consume=list):
    """Execute a pipeline query in the shared read-only database transaction."""
    # Import lazily so --demo and HTML generation do not require database setup.
    from load_data import get_connection, get_connection_to_insert

    engine = None
    try:
        if connection == "zeitauswahl":
            dbapi = get_connection_to_insert(db="zeitauswahl")
            engine = create_engine("postgresql+psycopg2://", creator=lambda: dbapi, poolclass=StaticPool)
        elif connection == "reader":
            engine = get_connection()
        else:
            raise ValueError("Unknown database connection.")
        if engine.dialect.name != "postgresql":
            raise ValueError("The reporting queries require PostgreSQL.")
        with engine.connect() as conn:
            with conn.begin():
                conn.execute(text("SET TRANSACTION READ ONLY"))
                conn.execute(text("SELECT set_config('statement_timeout', :timeout, true)"), {"timeout": f"{timeout}s"})
                conn.execute(text("SELECT set_config('TimeZone', :timezone, true)"), {"timezone": timezone})
                return consume(conn.execute(query, params).mappings())
    except DataError:
        raise
    except Exception as exc:
        # Database exceptions can contain connection strings and raw response values.
        raise DataError(f"{pipeline.upper()} database query failed ({type(exc).__name__}); check connection settings, access and view columns.") from None
    finally:
        if engine is not None:
            engine.dispose()
