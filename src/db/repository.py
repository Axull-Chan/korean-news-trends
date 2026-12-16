"""Writes articles and keywords. Idempotent: re-running never creates duplicates."""

import psycopg

from process.clean import Article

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


def save_articles(conn: psycopg.Connection, articles: list[Article]) -> int:
    """Insert new articles and their keywords in one transaction. Returns count inserted."""
    inserted = 0
    with conn.transaction(), conn.cursor() as cur:
        for a in articles:
            cur.execute(INSERT_ARTICLE, (a.source, a.title, a.summary, a.url, a.published_at))
            row = cur.fetchone()
            if row is None:  # URL already stored -> skip, keywords already there too
                continue
            inserted += 1
            cur.executemany(INSERT_KEYWORD, [(row[0], kw) for kw in a.keywords])
    return inserted
