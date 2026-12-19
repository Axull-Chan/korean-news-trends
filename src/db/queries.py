"""Read-only queries used by the web API (src/web/api.py)."""

from collections import defaultdict
from datetime import datetime

import psycopg
from psycopg.rows import dict_row

from db.connection import connect

# Articles per keyword in consecutive windows going back from now.
# bucket 0 = (now - window, now], bucket 1 = the window before that, ...
WINDOW_COUNTS = """
SELECT k.keyword,
       floor(extract(epoch FROM (now() - a.published_at)) / %(secs)s)::int AS bucket,
       count(*) AS n
FROM article_keywords k
JOIN articles a ON a.id = k.article_id
WHERE a.published_at >  now() - make_interval(secs => %(secs)s * (%(n_prev)s + 1))
  AND a.published_at <= now()
GROUP BY 1, 2
"""

KEYWORD_HOURLY = """
SELECT hour, article_count
FROM keyword_hourly_counts
WHERE keyword = %(kw)s AND hour >= date_trunc('hour', %(since)s::timestamptz)
ORDER BY hour
"""

KEYWORD_ARTICLES = """
SELECT a.published_at, a.source, a.title, a.url
FROM articles a
JOIN article_keywords k ON k.article_id = a.id
WHERE k.keyword = %(kw)s AND a.published_at >= %(since)s
ORDER BY a.published_at DESC
LIMIT %(limit)s
"""

HEADLINES = """
SELECT id, published_at, source, title, url
FROM articles
WHERE published_at > %(since)s AND published_at <= now()
"""

# Articles per keyword in `n` steps of `step` seconds going back from now (bucket 0 = newest)
SPARKLINES = """
SELECT k.keyword,
       floor(extract(epoch FROM (now() - a.published_at)) / %(step)s::int)::int AS bucket,
       count(*) AS n
FROM article_keywords k
JOIN articles a ON a.id = k.article_id
WHERE k.keyword = ANY(%(keywords)s)
  AND a.published_at > now() - make_interval(secs => %(step)s::int * %(n)s::int)
  AND a.published_at <= now()
GROUP BY 1, 2
"""

KEYWORD_SUGGESTIONS = """
SELECT keyword, count(*) AS articles
FROM article_keywords
WHERE keyword ILIKE %(pattern)s ESCAPE '\\'
GROUP BY keyword
ORDER BY articles DESC, keyword
LIMIT %(limit)s
"""

OVERVIEW = """
SELECT count(*)                       AS articles,
       count(DISTINCT source)         AS sources,
       max(fetched_at)                AS last_fetch,
       count(*) FILTER (WHERE published_at > now() - interval '24 hours') AS last_24h
FROM articles
"""


def window_counts(window_seconds: int, n_previous: int) -> dict[str, dict[int, int]]:
    """{keyword: {bucket: count}} — the input rank_trends() expects."""
    out: dict[str, dict[int, int]] = defaultdict(dict)
    with connect() as conn:
        rows = conn.execute(WINDOW_COUNTS, {"secs": window_seconds, "n_prev": n_previous})
        for keyword, bucket, n in rows:
            out[keyword][bucket] = n
    return dict(out)


def fetch_times(since: datetime) -> list[datetime]:
    """When fetches stored something, to the minute. With 15 outlets practically every run
    does; a run that finds nothing new is missing here, which RECOVERY easily bridges."""
    sql = "SELECT DISTINCT date_trunc('minute', fetched_at) FROM articles WHERE fetched_at > %s"
    with connect() as conn:
        return [t for (t,) in conn.execute(sql, (since,))]


def keyword_hourly(keyword: str, since: datetime) -> list[dict]:
    with connect() as conn, conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(KEYWORD_HOURLY, {"kw": keyword, "since": since}).fetchall()


def keyword_articles(keyword: str, since: datetime, limit: int = 100) -> list[dict]:
    with connect() as conn, conn.cursor(row_factory=dict_row) as cur:
        params = {"kw": keyword, "since": since, "limit": limit}
        return cur.execute(KEYWORD_ARTICLES, params).fetchall()


def headlines(since: datetime) -> list[dict]:
    """All articles published since `since`, for grouping into stories."""
    with connect() as conn, conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(HEADLINES, {"since": since}).fetchall()


def sparklines(keywords: list[str], step_seconds: int, n: int) -> dict[str, list[int]]:
    """{keyword: [count per step, oldest first]} over the last n steps."""
    out = {k: [0] * n for k in keywords}
    if not keywords:
        return out
    with connect() as conn:
        params = {"keywords": keywords, "step": step_seconds, "n": n}
        for keyword, bucket, count in conn.execute(SPARKLINES, params):
            if 0 <= bucket < n:
                out[keyword][n - 1 - bucket] = count
    return out


def keyword_suggestions(text: str, limit: int = 10) -> list[dict]:
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    with connect() as conn, conn.cursor(row_factory=dict_row) as cur:
        params = {"pattern": f"%{escaped}%", "limit": limit}
        return cur.execute(KEYWORD_SUGGESTIONS, params).fetchall()


def overview() -> dict:
    with connect() as conn, conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(OVERVIEW).fetchone()


PIPELINE_STATUS = "SELECT * FROM pipeline_status ORDER BY updated_at DESC LIMIT 1"


def pipeline_status() -> dict | None:
    """Latest consumer status, or None if the consumer has never run."""
    with connect() as conn, conn.cursor(row_factory=dict_row) as cur:
        try:
            return cur.execute(PIPELINE_STATUS).fetchone()
        except psycopg.errors.UndefinedTable:  # schema from before Phase 5
            return None


# Per source: when we last stored something new, and how many articles it published
# since we started watching it (max. 7 days), to know its usual rate.
SOURCE_FRESHNESS = """
WITH per AS (
    SELECT source,
           max(fetched_at)                                          AS last_new,
           greatest(min(fetched_at), now() - interval '7 days')     AS since
    FROM articles
    GROUP BY source
)
SELECT p.source, p.last_new, p.since,
       (SELECT count(*) FROM articles a
        WHERE a.source = p.source AND a.published_at BETWEEN p.since AND now()) AS published
FROM per p
ORDER BY p.source
"""


def source_freshness() -> list[dict]:
    with connect() as conn, conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(SOURCE_FRESHNESS).fetchall()
