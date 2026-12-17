"""Postgres connection settings come from environment variables (.env locally)."""

import os
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from psycopg.conninfo import make_conninfo

SCHEMA_FILE = Path(__file__).resolve().parents[2] / "sql" / "001_schema.sql"


def conninfo() -> str:
    load_dotenv()
    return make_conninfo(
        host=os.getenv("POSTGRES_HOST", "localhost"),
        port=os.getenv("POSTGRES_PORT", "5432"),
        user=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"],
        dbname=os.environ["POSTGRES_DB"],
    )


def connect() -> psycopg.Connection:
    return psycopg.connect(conninfo())


# Any fixed number; all processes that apply the schema agree on it
SCHEMA_LOCK_ID = 727_001


def apply_schema(conn: psycopg.Connection) -> None:
    """Idempotent: safe even if the docker init script already created the tables.

    Airflow runs several ingest tasks at once. Concurrent CREATE ... IF NOT EXISTS /
    CREATE OR REPLACE VIEW can still collide in Postgres, so take a transaction-level
    advisory lock: one process applies the schema at a time, the lock is released on commit.
    """
    conn.execute("SELECT pg_advisory_xact_lock(%s)", (SCHEMA_LOCK_ID,))
    conn.execute(SCHEMA_FILE.read_text(encoding="utf-8"))
    conn.commit()
