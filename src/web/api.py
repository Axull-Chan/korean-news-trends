"""JSON API for the HTML/JS front end in ./static (served by the same app).

Builds on the shared pieces (queries, trend score, story grouping, health rules in
web/health.py). Results are cached for CACHE_SECONDS.

Run: uvicorn web.api:app  (docker compose service "web")
"""

import os
import time
from datetime import UTC, datetime, timedelta
from functools import wraps
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, Query
from fastapi.staticfiles import StaticFiles

from db import queries
from process.keywords import extract_keywords
from process.stories import group_stories
from process.trend import DEFAULT_MIN_COUNT, DEFAULT_SMOOTHING, rank_trends
from web.health import newest_backup, pipeline_health, stale_sources

CACHE_SECONDS = 60
BACKUP_DIR = Path(os.getenv("BACKUP_DIR", "backups"))
STATIC_DIR = Path(__file__).parent / "static"

Window = Literal["1h", "24h", "7d"]
SearchRange = Literal["24h", "7d", "30d"]
SEARCH_RANGES = {"24h": timedelta(days=1), "7d": timedelta(days=7), "30d": timedelta(days=30)}
# window -> (length, previous windows for the trend baseline, sparkline step, steps)
WINDOWS: dict[str, tuple[timedelta, int, timedelta, int]] = {
    "1h": (timedelta(hours=1), 24, timedelta(minutes=30), 24),  # spark: last 12 h
    "24h": (timedelta(days=1), 7, timedelta(hours=3), 24),  # spark: last 3 days
    "7d": (timedelta(days=7), 4, timedelta(days=1), 28),  # spark: last 4 weeks
}

SOURCE_NAMES = {
    "yonhap": "연합뉴스",
    "yonhap_tv": "연합뉴스TV",
    "google_news": "구글뉴스",
    "hankyoreh": "한겨레",
    "khan": "경향신문",
    "donga": "동아일보",
    "chosun": "조선일보",
    "mk": "매일경제",
    "hankyung": "한국경제",
    "sbs": "SBS",
}


def cached(seconds: int = CACHE_SECONDS):
    """Tiny per-arguments TTL cache: the data changes every 10 minutes at most."""

    def deco(fn):
        store: dict = {}

        @wraps(fn)
        def wrapper(*args, **kwargs):
            key = (args, tuple(sorted(kwargs.items())))
            hit = store.get(key)
            if hit and time.monotonic() - hit[0] < seconds:
                return hit[1]
            value = fn(*args, **kwargs)
            store[key] = (time.monotonic(), value)
            return value

        wrapper.cache_clear = store.clear
        return wrapper

    return deco


def source_name(source: str) -> str:
    return SOURCE_NAMES.get(source, source)


def iso(dt: datetime | None) -> str | None:
    return dt.astimezone(UTC).isoformat() if dt else None


app = FastAPI(title="Korean News Trends", docs_url="/api/docs", openapi_url="/api/openapi.json")


@app.get("/api/overview")
@cached()
def overview() -> dict:
    o = queries.overview()
    return {**o, "last_fetch": iso(o["last_fetch"])}


@app.get("/api/health")
@cached(15)
def health() -> dict:
    now = datetime.now(UTC)
    status = queries.pipeline_status()
    freshness = queries.source_freshness()
    stale = stale_sources(freshness, now)
    last_backup = newest_backup(BACKUP_DIR, os.getenv("POSTGRES_DB", "news"))
    level, message = pipeline_health(status, now, stale, last_backup)
    quiet = sorted(freshness, key=lambda r: r["last_new"])[:3]
    return {
        "level": level,
        "message": message,
        "lag": status["lag"] if status else None,
        "processed": status["processed_total"] if status else None,
        "inserted": status["inserted_total"] if status else None,
        "last_batch": iso(status["last_message_at"]) if status else None,
        "dlq": status["dlq_total"] if status else None,
        "last_backup": iso(last_backup),
        "quietest": [
            {
                "source": r["source"],
                "name": source_name(r["source"]),
                "last_new": iso(r["last_new"]),
            }
            for r in quiet
        ],
    }


@app.get("/api/stories")
@cached()
def stories(window: Window = "24h", limit: int = Query(15, ge=1, le=50)) -> dict:
    length = WINDOWS[window][0]
    rows = queries.headlines(datetime.now(UTC) - length)
    by_id = {r["id"]: r for r in rows}
    found = group_stories(
        {r["id"]: set(extract_keywords(r["title"])) for r in rows},
        {r["id"]: r["source"] for r in rows},
        limit=limit,
    )
    out = []
    for s in found:
        arts = [by_id[a] for a in s.article_ids]
        per_source: dict[str, int] = {}
        for a in arts:
            per_source[a["source"]] = per_source.get(a["source"], 0) + 1
        out.append(
            {
                "title": arts[0]["title"],
                "url": arts[0]["url"],
                "keywords": s.keywords[:6],
                "article_count": len(arts),
                "sources": [
                    {"source": src, "name": source_name(src), "count": n}
                    for src, n in sorted(per_source.items(), key=lambda kv: (-kv[1], kv[0]))
                ],
                "first": iso(min(a["published_at"] for a in arts)),
                "latest": iso(max(a["published_at"] for a in arts)),
                "articles": [
                    {
                        "title": a["title"],
                        "url": a["url"],
                        "source": a["source"],
                        "name": source_name(a["source"]),
                        "published_at": iso(a["published_at"]),
                    }
                    for a in arts
                ],
            }
        )
    return {"window": window, "headlines": len(rows), "stories": out}


@app.get("/api/trends")
@cached()
def trends(
    window: Window = "24h",
    limit: int = Query(12, ge=1, le=50),
    min_count: int = Query(DEFAULT_MIN_COUNT, ge=1),
    smoothing: float = Query(DEFAULT_SMOOTHING, gt=0),
) -> dict:
    length, n_prev, step, steps = WINDOWS[window]
    counts = queries.window_counts(int(length.total_seconds()), n_prev)
    history = len({b for buckets in counts.values() for b in buckets if b > 0})
    ranked = rank_trends(counts, n_prev, smoothing=smoothing, min_count=min_count, limit=limit)
    top = sorted(counts, key=lambda k: (-counts[k].get(0, 0), k))[:limit]
    spark = queries.sparklines(
        sorted({t.keyword for t in ranked} | set(top)), int(step.total_seconds()), steps
    )

    def item(keyword: str, current: int, baseline: float, score: float | None) -> dict:
        return {
            "keyword": keyword,
            "current": current,
            "baseline": round(baseline, 2),
            "score": round(score, 2) if score is not None else None,
            "spark": spark.get(keyword, []),
        }

    return {
        "window": window,
        "previous_windows": n_prev,
        "windows_with_data": history,
        "spark_step_seconds": int(step.total_seconds()),
        "rising": [item(t.keyword, t.current, t.baseline, t.score) for t in ranked],
        "top": [
            item(
                k,
                counts[k].get(0, 0),
                sum(counts[k].get(i, 0) for i in range(1, n_prev + 1)) / n_prev,
                None,
            )
            for k in top
        ],
    }


@app.get("/api/keyword")
@cached()
def keyword(kw: str = Query(..., min_length=1, max_length=50), window: SearchRange = "7d") -> dict:
    since = datetime.now(UTC) - SEARCH_RANGES[window]
    return {
        "keyword": kw,
        "window": window,
        "hourly": [
            {"hour": iso(r["hour"]), "count": r["article_count"]}
            for r in queries.keyword_hourly(kw, since)
        ],
        "articles": [
            {**a, "name": source_name(a["source"]), "published_at": iso(a["published_at"])}
            for a in queries.keyword_articles(kw, since)
        ],
    }


@app.get("/api/suggest")
@cached()
def suggest(q: str = Query(..., min_length=1, max_length=50)) -> list[dict]:
    return queries.keyword_suggestions(q)


@app.get("/api/ping")
def ping() -> dict:
    return {"ok": True}


# Front end: index.html, app.js, style.css (no build step). Mounted last so /api wins.
class RevalidatedStaticFiles(StaticFiles):
    """Browsers must check for a newer file on every load (a cheap 304 when unchanged),
    so a rebuilt front end shows up without a hard reload."""

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


app.mount("/", RevalidatedStaticFiles(directory=STATIC_DIR, html=True), name="static")
