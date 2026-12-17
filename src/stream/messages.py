"""Kafka settings and the message format of the news.raw topic.

One message = one raw feed item, as JSON. Key = source, so all items of one source
land in the same partition (in order). `schema_version` lets the format change later
without breaking a consumer that still has old messages to read.
"""

import json
import os
from datetime import datetime

from dotenv import load_dotenv

from ingest.fetch import RawArticle

RAW_TOPIC = "news.raw"
DLQ_TOPIC = "news.raw.dlq"  # messages the consumer could not process
SCHEMA_VERSION = 1


def bootstrap_servers() -> str:
    load_dotenv()
    # Inside Compose: kafka:9092 (set in docker-compose.yml). From your machine: KAFKA_PORT.
    return os.getenv("KAFKA_BOOTSTRAP_SERVERS") or f"localhost:{os.getenv('KAFKA_PORT', '9094')}"


class MessageError(ValueError):
    """The message can never be processed (bad JSON, missing field, unknown version)."""


def encode(raw: RawArticle, fetched_at: datetime) -> bytes:
    return json.dumps(
        {
            "schema_version": SCHEMA_VERSION,
            "source": raw.source,
            "title": raw.title,
            "summary": raw.summary,
            "url": raw.url,
            "published_at": raw.published_at.isoformat() if raw.published_at else None,
            "fetched_at": fetched_at.isoformat(),
        },
        ensure_ascii=False,  # keep Korean readable when inspecting the topic
    ).encode("utf-8")


def decode(value: bytes | None) -> tuple[RawArticle, datetime]:
    try:
        d = json.loads(value or b"")
        if d.get("schema_version") != SCHEMA_VERSION:
            raise MessageError(f"unknown schema_version {d.get('schema_version')!r}")
        published = d["published_at"]
        raw = RawArticle(
            source=d["source"],
            title=d["title"],
            summary=d["summary"],
            url=d["url"],
            published_at=datetime.fromisoformat(published) if published else None,
        )
        fetched_at = datetime.fromisoformat(d["fetched_at"])
    except MessageError:
        raise
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise MessageError(f"{type(exc).__name__}: {exc}") from exc
    if fetched_at.tzinfo is None:
        raise MessageError("fetched_at has no timezone")
    return raw, fetched_at
