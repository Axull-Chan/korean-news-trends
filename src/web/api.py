"""JSON API for the HTML/JS front end in ./static (served by the same app).

Builds on the shared pieces (queries, trend score, story grouping, health rules in
web/health.py). Results are cached for CACHE_SECONDS.

Run: uvicorn web.api:app  (docker compose service "web")
"""

import math
import os
import time
from collections import Counter
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from functools import wraps
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Query
from fastapi.staticfiles import StaticFiles

from db import queries
from process.coverage import collected_spans, window_coverage, without_nights
from process.keywords import canonical, extract_keywords, full_terms
from process.stories import Story, group_stories
from process.trend import (
    DEFAULT_MIN_COUNT,
    DEFAULT_SMOOTHING,
    rank_trends,
    usable_windows,
    usual_level,
)
from web.awake import AwakeClock
from web.health import CATCHING_UP, newest_backup, pipeline_health, stale_sources

CACHE_SECONDS = 60
RELATED_MIN_SHARED = 2  # one shared word is not enough: 탄핵 alone links a Philippine impeachment
RELATED_LIMIT = 6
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
    "newsis": "뉴시스",
    "seoul": "서울신문",
    "nocut": "노컷뉴스",
    "kmib": "국민일보",
    "segye": "세계일보",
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


awake_clock = AwakeClock()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    awake_clock.start()
    yield


app = FastAPI(
    lifespan=lifespan,
    title="Korean News Trends",
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
)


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
    awake_since = awake_clock.tick(now)
    spans = collected_spans(queries.fetch_times(now - timedelta(days=7)))
    stale = stale_sources(freshness, now, without_nights(spans))
    last_backup = newest_backup(BACKUP_DIR, os.getenv("POSTGRES_DB", "news"))
    level, message = pipeline_health(status, now, stale, last_backup, awake_since)
    quiet = sorted(freshness, key=lambda r: r["last_new"])[:3]
    return {
        "level": level,
        "message": message,
        "catching_up": message == CATCHING_UP,  # too early to judge: the alerts wait
        "awake_since": iso(awake_since),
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


@cached()
def grouping(window: str) -> dict:
    """Every story in the window, plus what the story endpoints need to describe them."""
    rows = queries.headlines(datetime.now(UTC) - WINDOWS[window][0])
    keywords = {r["id"]: set(extract_keywords(r["title"])) for r in rows}
    found = group_stories(keywords, {r["id"]: r["source"] for r in rows}, limit=len(rows))
    return {
        "by_id": {r["id"]: r for r in rows},
        "stories": found,
        # in how many headlines each word appears: rarer shared words say more
        "df": Counter(k for kws in keywords.values() for k in kws),
    }


def article_json(a: dict) -> dict:
    return {
        "id": a["id"],
        "title": a["title"],
        "url": a["url"],
        "source": a["source"],
        "name": source_name(a["source"]),
        "published_at": iso(a["published_at"]),
    }


def story_json(s: Story, by_id: dict) -> dict:
    arts = [by_id[a] for a in s.article_ids]
    per_source = Counter(a["source"] for a in arts)
    return {
        # a story has no stored id: it is named by its most typical article, and found
        # again later by any of its articles (stories are regrouped on every refresh)
        "id": arts[0]["id"],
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
        "articles": [article_json(a) for a in arts],
    }


@app.get("/api/stories")
@cached()
def stories(window: Window = "24h", limit: int = Query(15, ge=1, le=50)) -> dict:
    g = grouping(window)
    return {
        "window": window,
        "headlines": len(g["by_id"]),
        "stories": [story_json(s, g["by_id"]) for s in g["stories"][:limit]],
    }


def related_stories(story: Story, g: dict, exclude: set[int] = frozenset()) -> list[dict]:
    """Other stories of the last 7 days that share at least two story keywords, strongest
    link first. Shared words are returned so the page can say why a story is related."""
    n = len(g["by_id"])
    mine, own_articles = set(story.keywords), set(story.article_ids) | exclude
    scored = []
    for other in g["stories"]:
        if own_articles & set(other.article_ids):
            continue  # the same event, grouped a little differently in the 7-day window
        shared = mine & set(other.keywords)
        if len(shared) < RELATED_MIN_SHARED:
            continue
        weight = sum(math.log(n / g["df"][k]) for k in shared)
        scored.append((weight, other, shared))
    scored.sort(key=lambda t: (-t[0], t[1].article_ids[0]))
    out = []
    for _, other, shared in scored[:RELATED_LIMIT]:
        item = story_json(other, g["by_id"])
        del item["articles"]
        item["shared"] = [k for k in other.keywords if k in shared]
        out.append(item)
    return out


@app.get("/api/story")
@cached()
def story(id: int = Query(..., ge=0), window: Window = "24h") -> dict:
    """The story containing article `id`: looked up in `window`, then in the last 7 days
    (a story drops out of a short window as it ages)."""
    for w in dict.fromkeys([window, "7d"]):
        g = grouping(w)
        found = next((s for s in g["stories"] if id in s.article_ids), None)
        if found:
            week = grouping("7d")
            # the same event in the 7-day grouping: the story sharing the most articles (not
            # the one holding article `id`, which may be a stray in a mixed story)
            mine = set(found.article_ids)
            overlap, in_week = max(
                ((len(mine & set(s.article_ids)), s) for s in week["stories"]),
                key=lambda t: t[0],
                default=(0, found),
            )
            return {
                "window": w,
                "story": story_json(found, g["by_id"]),
                "related": related_stories(in_week if overlap else found, week, exclude=mine),
            }
    raise HTTPException(404, "This article is not part of a story in the last 7 days.")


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
    now = datetime.now(UTC)
    # one window further back: a fetch just after a window still covers its end
    spans = collected_spans(queries.fetch_times(now - length * (n_prev + 2)))
    coverage = window_coverage(spans, now, length, n_prev)
    ranked = rank_trends(
        counts, n_prev, smoothing=smoothing, min_count=min_count, limit=limit, coverage=coverage
    )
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
        "windows_with_data": len(usable_windows(n_prev, coverage)),
        "current_coverage": round(coverage[0], 2),
        "spark_step_seconds": int(step.total_seconds()),
        "rising": [item(t.keyword, t.current, t.baseline, t.score) for t in ranked],
        "top": [
            item(
                k,
                counts[k].get(0, 0),
                usual_level(counts[k], n_prev, coverage),
                None,
            )
            for k in top
        ],
    }


@app.get("/api/keyword")
@cached()
def keyword(kw: str = Query(..., min_length=1, max_length=50), window: SearchRange = "7d") -> dict:
    kw = canonical(kw)  # 토허구역 is stored as 토지거래허가구역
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
    found = queries.keyword_suggestions(q)
    # 토허 is not part of 토지거래허가구역, so the database cannot match it
    for term in full_terms(q):
        found += [s for s in queries.keyword_suggestions(term) if s["keyword"] == term]
    unique = {s["keyword"]: s for s in found}.values()
    return sorted(unique, key=lambda s: (-s["articles"], s["keyword"]))[:10]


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
