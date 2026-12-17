"""One ingestion run: fetch RSS -> clean -> dedupe -> extract nouns -> store.

Usage:
    news-ingest                  # all sources
    news-ingest --source donga   # one source (this is what each Airflow task runs)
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
from process.clean import clean_article, dedupe_by_summary, dedupe_by_url
from process.keywords import extract_keywords

log = logging.getLogger("ingest")


def feeds_for(source: str | None) -> list[Feed]:
    if source is None:
        return FEEDS
    selected = [f for f in FEEDS if f.source == source]
    if not selected:
        known = sorted({f.source for f in FEEDS})
        raise SystemExit(f"unknown source {source!r}; known: {', '.join(known)}")
    return selected


def run(feeds: list[Feed]) -> dict:
    fetched_at = datetime.now(UTC)
    raw, errors = fetch_all(feeds)

    cleaned = [a for r in raw if (a := clean_article(r, fetched_at)) is not None]
    unique = dedupe_by_summary(dedupe_by_url(cleaned))
    for a in unique:
        a.keywords = extract_keywords(f"{a.title} {a.summary or ''}")

    inserted = 0
    if unique:
        with connect() as conn:
            apply_schema(conn)
            inserted = save_articles(conn, unique)

    stats = {
        "feeds": len(feeds),
        "failed_feeds": len(errors),
        "fetched": len(raw),
        "unique": len(unique),
        "inserted": inserted,
        "already_stored": len(unique) - inserted,
    }
    log.info("done: %s", stats)
    return stats


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", help="only ingest feeds of this source, e.g. yonhap")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    feeds = feeds_for(args.source)
    stats = run(feeds)
    print(json.dumps(stats))  # last stdout line -> Airflow XCom
    # Fail (so Airflow retries) only if every selected feed failed.
    # A partial failure is logged as a warning and the good feeds are still stored.
    sys.exit(1 if stats["failed_feeds"] == stats["feeds"] else 0)


if __name__ == "__main__":
    main()
