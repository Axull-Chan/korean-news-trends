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


def apply_schema(conn: psycopg.Connection) -> None:
    """Idempotent: safe even if the docker init script already created the tables."""
    conn.execute(SCHEMA_FILE.read_text(encoding="utf-8"))
    conn.commit()
