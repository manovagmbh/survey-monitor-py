"""Datenbankzugriffe und Produktnamen-Helfer.

Die Datei erstellt Reader- und Writer-Verbindungen fuer die Kategorisierung.
Ausserdem trennt sie Produktnamen in Kartenart und Personentyp.
"""

import os
from collections.abc import Iterable
from typing import Any

import pandas as pd
import psycopg2
import sqlalchemy
from sqlalchemy.pool import StaticPool
from dotenv import load_dotenv


def create_sqlalchemy_engine(db_url: str):
    """Erstellt eine SQLAlchemy-Engine."""

    return sqlalchemy.create_engine(db_url)


def _is_sqlalchemy_connectable(conn: Any) -> bool:
    return hasattr(conn, "dialect") and (
        hasattr(conn, "connect") or hasattr(conn, "execute")
    )


def _dbapi_connection_as_sqlalchemy_engine(conn: Any):
    """Wrappt eine bestehende DBAPI-Verbindung fuer pandas.read_sql."""

    return sqlalchemy.create_engine(
        "postgresql+psycopg2://",
        creator=lambda: conn,
        poolclass=StaticPool,
    )


def read_sql(sql: str, conn: Any, params: Any | None = None) -> pd.DataFrame:
    """Liest SQL ueber pandas mit einem SQLAlchemy-Connectable.

    Pandas warnt bei psycopg2-DBAPI-Verbindungen. Fuer reine Lesezugriffe wird
    so ein bestehender DBAPI-Connect in eine SQLAlchemy-Engine gewrappt, ohne
    die Writer-API der restlichen Anwendung zu aendern.
    """

    connectable = (
        conn
        if _is_sqlalchemy_connectable(conn)
        else _dbapi_connection_as_sqlalchemy_engine(conn)
    )
    return pd.read_sql(sql, connectable, params=params)


def create_psycopg2_connection(*, database: str, user: str, password: str, host: str, port: int, sslmode: str):
    """Erstellt eine psycopg2-Verbindung."""

    return psycopg2.connect(
        host=host,
        port=port,
        database=database,
        user=user,
        password=password,
        sslmode=sslmode,
    )


def _get_writer_config(db: str) -> dict:
    load_dotenv()

    database_map = {
        "bewegungsdaten": os.getenv("DB_WRITER_NAME_BW"),
        "flowboard": os.getenv("DB_WRITER_NAME_FB"),
        "zeitauswahl": os.getenv("DB_WRITER_NAME_ZA"),
        "mailinterface": os.getenv("DB_WRITER_NAME_MI") or os.getenv("DB_WRITER_NAME_MAILINTERFACE"),
    }

    database = database_map.get(db, "bewegungsdaten")
    user = os.getenv("DB_WRITER_USER")
    password = os.getenv("DB_WRITER_PASSWORD")
    host = os.getenv("DB_WRITER_HOST", "db01.manova.internal")
    port = int(os.getenv("DB_WRITER_PORT", 5432))
    sslmode = os.getenv("DB_WRITER_SSLMODE", "require")

    missing = [
        var
        for var, val in [
            ("DB_WRITER_HOST", host),
            ("DB_WRITER_PORT", port),
            ("DB_WRITER_NAME", database),
            ("DB_WRITER_USER", user),
            ("DB_WRITER_PASSWORD", password),
        ]
        if not val
    ]
    if missing:
        raise ValueError(f"Missing required environment variables: {missing}")

    return {
        "database": database,
        "user": user,
        "password": password,
        "host": host,
        "port": port,
        "sslmode": sslmode,
    }

def get_connection():
    """Oeffnet die Reader-Verbindung."""
    load_dotenv()

    db_url = os.getenv("DB_READER_URL") or os.getenv("DATABASE_URL")

    if not db_url:
        raise ValueError("DB_READER_URL environment variable is not set.")

    return create_sqlalchemy_engine(db_url)


def get_connection_to_insert(db='bewegungsdaten'):
    """Oeffnet eine Writer-Verbindung."""
    cfg = _get_writer_config(db)
    return create_psycopg2_connection(**cfg)


def close_database_connection(conn: Any) -> None:
    """Schliesst eine Datenbankverbindung oder SQLAlchemy-Engine."""

    if conn is None:
        return

    dispose = getattr(conn, "dispose", None)
    if callable(dispose):
        dispose()
        return

    close = getattr(conn, "close", None)
    if callable(close):
        close()


def close_database_connections(connections: Iterable[Any]) -> None:
    """Schliesst mehrere DB-Verbindungen, ohne Duplikate doppelt zu schliessen."""

    seen: set[int] = set()
    for conn in connections:
        if conn is None:
            continue
        conn_id = id(conn)
        if conn_id in seen:
            continue
        seen.add(conn_id)
        close_database_connection(conn)


def fetch_area_label_map(conn) -> dict[int, str]:
    """Laedt Area-Labels als Mapping von areaid auf Seilbahnname."""

    area_df = read_sql(
        """
        SELECT areaid, label
        FROM flowboard.area
        """,
        conn,
    )
    area_df = area_df.dropna(subset=["areaid", "label"]).copy()
    area_df["areaid"] = pd.to_numeric(area_df["areaid"], errors="coerce")
    area_df = area_df.dropna(subset=["areaid"])
    area_df["areaid"] = area_df["areaid"].astype(int)
    area_df["label"] = area_df["label"].astype(str)

    return area_df.drop_duplicates(subset=["areaid"]).set_index("areaid")["label"].to_dict()
