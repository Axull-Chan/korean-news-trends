"""One ingestion run: fetch RSS, then publish raw items to Kafka (default) or store directly.

Usage:
    news-ingest                           # all sources -> Kafka topic news.raw
    news-ingest --source donga            # one source (this is what each Airflow task runs)
    news-ingest --direct                  # no Kafka: clean, extract keywords, write to Postgres
"""

import argparse
import json
import logging
import sys
from datetime import UTC, datetime

from db.connection import apply_schema, connect
from db.repository import save_articles
from ingest.feeds import FEEDS, Feed
from ingest.fetch import fetch_all
from process.pipeline import process_raw

log = logging.getLogger("ingest")


def feeds_for(source: str | None) -> list[Feed]:
    if source is None:
        return FEEDS
    selected = [f for f in FEEDS if f.source == source]
    if not selected:
        known = sorted({f.source for f in FEEDS})
        raise SystemExit(f"unknown source {source!r}; known: {', '.join(known)}")
    return selected


def run(feeds: list[Feed], direct: bool = False) -> dict:
    fetched_at = datetime.now(UTC)
    raw, errors = fetch_all(feeds)
    stats = {"feeds": len(feeds), "failed_feeds": len(errors), "fetched": len(raw)}

    if direct:
        unique = process_raw([(r, fetched_at) for r in raw])
        inserted = 0
        if unique:
            with connect() as conn:
                apply_schema(conn)
                inserted = save_articles(conn, unique)
        stats |= {"unique": len(unique), "inserted": inserted}
    else:
        # Imported here so --direct never loads the Kafka client
        from stream.producer import publish

        stats["published"] = publish(raw, fetched_at) if raw else 0

    log.info("done: %s", stats)
    return stats


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", help="only ingest feeds of this source, e.g. yonhap")
    parser.add_argument(
        "--direct", action="store_true", help="skip Kafka and write to Postgres directly"
    )
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    feeds = feeds_for(args.source)
    stats = run(feeds, direct=args.direct)  # Kafka errors raise -> exit 1
    print(json.dumps(stats))  # last stdout line -> Airflow XCom
    # Fail (so Airflow retries) only if every selected feed failed.
    # A partial failure is logged as a warning and the good feeds are still stored.
    sys.exit(1 if stats["failed_feeds"] == stats["feeds"] else 0)


if __name__ == "__main__":
    main()
