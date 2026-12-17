"""Writes articles and keywords. Idempotent: re-running never creates duplicates."""

import psycopg

from process.clean import MIN_DEDUPE_SUMMARY_CHARS, Article

INSERT_ARTICLE = """
INSERT INTO articles (source, title, summary, url, published_at)
VALUES (%s, %s, %s, %s, %s)
ON CONFLICT (url) DO NOTHING
RETURNING id
"""

INSERT_KEYWORD = """
INSERT INTO article_keywords (article_id, keyword)
VALUES (%s, %s)
ON CONFLICT (article_id, keyword) DO NOTHING
"""


# Same story re-posted under a new URL in an EARLIER batch (dedupe_by_summary only sees
# the current batch). md5() matches the index; the summary comparison guards collisions.
SUMMARY_EXISTS = """
SELECT 1 FROM articles
WHERE source = %s AND md5(summary) = md5(%s) AND summary = %s
LIMIT 1
"""

UPSERT_STATUS = """
INSERT INTO pipeline_status
    (consumer, updated_at, last_message_at, lag, processed_total, inserted_total, dlq_total)
VALUES (%s, now(), %s, %s, %s, %s, %s)
ON CONFLICT (consumer) DO UPDATE SET
    updated_at = now(),
    last_message_at = COALESCE(EXCLUDED.last_message_at, pipeline_status.last_message_at),
    lag = EXCLUDED.lag,
    processed_total = EXCLUDED.processed_total,
    inserted_total = EXCLUDED.inserted_total,
    dlq_total = EXCLUDED.dlq_total
"""


def save_articles(conn: psycopg.Connection, articles: list[Article]) -> int:
    """Insert new articles and their keywords in one transaction. Returns count inserted."""
    inserted = 0
    with conn.transaction(), conn.cursor() as cur:
        for a in articles:
            if a.summary and len(a.summary) >= MIN_DEDUPE_SUMMARY_CHARS:
                cur.execute(SUMMARY_EXISTS, (a.source, a.summary, a.summary))
                if cur.fetchone():
                    continue
            cur.execute(INSERT_ARTICLE, (a.source, a.title, a.summary, a.url, a.published_at))
            row = cur.fetchone()
            if row is None:  # URL already stored -> skip, keywords already there too
                continue
            inserted += 1
            cur.executemany(INSERT_KEYWORD, [(row[0], kw) for kw in a.keywords])
    return inserted


def save_pipeline_status(conn: psycopg.Connection, consumer: str, **s) -> None:
    """One row per consumer group; the dashboard's pipeline panel reads it."""
    with conn.transaction():
        conn.execute(
            UPSERT_STATUS,
            (
                consumer,
                s["last_message_at"],
                s["lag"],
                s["processed_total"],
                s["inserted_total"],
                s["dlq_total"],
            ),
        )
