"""Streamlit dashboard.  Run:  make dashboard  (or: uv run streamlit run src/dashboard/app.py)"""

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

from dashboard.health import newest_backup, pipeline_health, stale_sources
from db import queries
from process.keywords import extract_keywords
from process.stories import group_stories
from process.trend import DEFAULT_MIN_COUNT, DEFAULT_SMOOTHING, rank_trends

KST = "Asia/Seoul"
BACKUP_DIR = Path(os.getenv("BACKUP_DIR", "backups"))  # /backups in Docker, ./backups locally
CACHE_SECONDS = 60

# label -> (window length, how many previous windows form the baseline)
WINDOWS = {
    "1h": (timedelta(hours=1), 24),  # last hour vs. the 24 hours before
    "24h": (timedelta(days=1), 7),  # last day vs. the 7 days before
    "7d": (timedelta(days=7), 4),  # last week vs. the 4 weeks before
}

st.set_page_config(page_title="Korean News Trends", page_icon="📰", layout="wide")


# ---------- cached data access (re-queried at most once a minute) ----------


@st.cache_data(ttl=CACHE_SECONDS)
def load_overview() -> dict:
    return queries.overview()


@st.cache_data(ttl=CACHE_SECONDS)
def load_window_counts(window_seconds: int, n_previous: int) -> dict:
    return queries.window_counts(window_seconds, n_previous)


@st.cache_data(ttl=CACHE_SECONDS)
def load_articles(keyword: str, since: datetime) -> pd.DataFrame:
    df = pd.DataFrame(
        queries.keyword_articles(keyword, since),
        columns=["published_at", "source", "title", "url"],
    )
    df["published_at"] = df["published_at"].dt.tz_convert(KST)
    return df


@st.cache_data(ttl=CACHE_SECONDS)
def load_hourly(keyword: str, since: datetime) -> pd.DataFrame:
    rows = queries.keyword_hourly(keyword, since)
    hours = pd.date_range(
        since.replace(minute=0, second=0, microsecond=0), freq="h", end=datetime.now(UTC), tz=UTC
    )
    counts = pd.Series({r["hour"]: r["article_count"] for r in rows}, dtype="int64")
    # hours with no mentions are 0, not missing, so the line drops to the floor
    series = counts.reindex(hours, fill_value=0)
    return pd.DataFrame({"hour": series.index.tz_convert(KST), "articles": series.values})


@st.cache_data(ttl=CACHE_SECONDS)
def load_stories(window_seconds: int, limit: int = 15) -> list[dict]:
    since = datetime.now(UTC) - timedelta(seconds=window_seconds)
    rows = queries.headlines(since)
    # stories are grouped on HEADLINE keywords (see process/stories.py for why)
    found = group_stories(
        {r["id"]: set(extract_keywords(r["title"])) for r in rows},
        {r["id"]: r["source"] for r in rows},
        limit=limit,
    )
    by_id = {r["id"]: r for r in rows}
    out = []
    for s in found:
        df = pd.DataFrame(
            [by_id[a] for a in s.article_ids], columns=["published_at", "source", "title", "url"]
        )
        df["published_at"] = df["published_at"].dt.tz_convert(KST)
        out.append({"keywords": s.keywords, "sources": s.sources, "articles": df})
    return out


@st.cache_data(ttl=15)
def load_pipeline_status() -> dict | None:
    return queries.pipeline_status()


@st.cache_data(ttl=CACHE_SECONDS)
def load_source_freshness() -> list[dict]:
    return queries.source_freshness()


@st.cache_data(ttl=CACHE_SECONDS)
def load_suggestions(text: str) -> list[dict]:
    return queries.keyword_suggestions(text)


# ---------- UI pieces ----------


def articles_table(keyword: str, since: datetime) -> None:
    df = load_articles(keyword, since)
    st.caption(f"{len(df)} article(s) mentioning **{keyword}** (newest first, max 100)")
    st.dataframe(
        df,
        hide_index=True,
        width="stretch",
        column_config={
            "published_at": st.column_config.DatetimeColumn(
                "Published (KST)", format="MM-DD HH:mm"
            ),
            "source": "Source",
            "title": st.column_config.TextColumn("Title", width="large"),
            "url": st.column_config.LinkColumn("Link", display_text="open ↗"),
        },
    )


def sidebar() -> tuple[str, int, float]:
    st.sidebar.header("Settings")
    window = st.sidebar.radio("Time window", list(WINDOWS), index=1, horizontal=True)
    min_count = st.sidebar.slider(
        "Minimum mentions",
        1,
        20,
        DEFAULT_MIN_COUNT,
        help="Keywords with fewer articles in the current window are ignored (noise).",
    )
    smoothing = st.sidebar.number_input(
        "Smoothing",
        0.1,
        20.0,
        DEFAULT_SMOOTHING,
        0.5,
        help="Added to both sides of the ratio. Higher = small counts spike less.",
    )
    length, n_prev = WINDOWS[window]
    st.sidebar.markdown(
        f"**Trend score** = (articles in last {window} + smoothing) ÷ "
        f"(average of the previous {n_prev} windows + smoothing).  \n"
        "1.0 = usual level · 3.0 = three times usual."
    )
    if st.sidebar.button("Refresh data"):
        st.cache_data.clear()
    pipeline_panel()
    return window, min_count, smoothing


def pipeline_panel() -> None:
    """Collapsed by default: for whoever runs the pipeline, not for readers."""
    status = load_pipeline_status()
    now = datetime.now(UTC)
    freshness = load_source_freshness()
    last_backup = newest_backup(BACKUP_DIR, os.getenv("POSTGRES_DB", "news"))
    level, message = pipeline_health(status, now, stale_sources(freshness, now), last_backup)
    icon = {"ok": "🟢", "warning": "🟡", "error": "🔴"}[level]
    with st.sidebar.expander(f"{icon} Pipeline health", expanded=level == "error"):
        st.write(message)
        if status:
            last = status["last_message_at"]
            last_kst = pd.Timestamp(last).tz_convert(KST).strftime("%m-%d %H:%M") if last else "—"
            lag = status["lag"] if status["lag"] is not None else "?"
            dlq = status["dlq_total"] if status["dlq_total"] is not None else "?"
            st.markdown(
                f"- Waiting in Kafka: **{lag}**\n"
                f"- Last batch (KST): **{last_kst}**\n"
                f"- Since consumer start: {status['processed_total']:,} messages, "
                f"{status['inserted_total']:,} new articles"
                f"\n- In the DLQ (kept 7 days): **{dlq}**"
            )
        if last_backup:
            backup_kst = pd.Timestamp(last_backup).tz_convert(KST).strftime("%m-%d %H:%M")
            st.markdown(f"- Last backup (KST): **{backup_kst}**")
        else:
            st.markdown("- Last backup: **none yet** (nightly at 03:00 KST, or `make backup`)")
        quiet = sorted(freshness, key=lambda r: r["last_new"])[:3]
        if quiet:
            st.caption(
                "Longest without a new article: "
                + ", ".join(
                    f"{r['source']} {(now - r['last_new']).total_seconds() / 3600:.1f} h"
                    for r in quiet
                )
            )


def header() -> None:
    st.title("📰 Korean News Trends")
    ov = load_overview()
    if ov["articles"] == 0:
        # Fresh install: the ingest job may still be fetching. Don't cache the empty
        # result, so a reload a moment later shows data.
        st.cache_data.clear()
        st.info(
            "No articles yet. The first ingestion run is probably still fetching feeds. "
            "Reload this page in a minute."
        )
        st.stop()
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Articles stored", f"{ov['articles']:,}")
    c2.metric("Published in last 24h", f"{ov['last_24h']:,}")
    c3.metric("Sources", ov["sources"])
    last = ov["last_fetch"]
    c4.metric(
        "Last fetch (KST)",
        pd.Timestamp(last).tz_convert(KST).strftime("%m-%d %H:%M") if last else "—",
    )


def top_tab(window: str, min_count: int, smoothing: float) -> None:
    length, n_prev = WINDOWS[window]
    counts = load_window_counts(int(length.total_seconds()), n_prev)
    since = datetime.now(UTC) - length

    history_windows = len({b for buckets in counts.values() for b in buckets if b > 0})
    coverage = f"{history_windows} of {n_prev} previous windows contain data."
    if history_windows < n_prev / 2:
        st.info(
            f"Not enough history yet: only {coverage} Baselines are mostly 0, so the trend score "
            "mostly follows the raw count. It becomes meaningful as more data is collected."
        )
    else:
        st.caption(f"Baseline: {coverage}")

    left, right = st.columns(2)

    with left:
        st.subheader(f"Most mentioned · last {window}")
        top = sorted(((k, b.get(0, 0)) for k, b in counts.items()), key=lambda x: (-x[1], x[0]))
        top_df = pd.DataFrame([t for t in top if t[1] > 0][:20], columns=["keyword", "articles"])
        if top_df.empty:
            st.write("No articles in this window yet.")
        else:
            fig = px.bar(top_df, x="articles", y="keyword", orientation="h", height=560)
            fig.update_layout(
                yaxis={"autorange": "reversed", "title": None},
                margin={"l": 0, "r": 0, "t": 10, "b": 0},
            )
            st.plotly_chart(fig, width="stretch")

    with right:
        st.subheader(f"Trending · last {window}")
        trends = rank_trends(counts, n_prev, smoothing=smoothing, min_count=min_count, limit=20)
        trend_df = pd.DataFrame(
            [(t.keyword, t.current, round(t.baseline, 2), round(t.score, 2)) for t in trends],
            columns=["keyword", "now", "usual", "score"],
        )
        st.caption("Click a row to see its articles below.")
        event = st.dataframe(
            trend_df,
            hide_index=True,
            width="stretch",
            height=560,
            on_select="rerun",
            selection_mode="single-row",
            key=f"trend_table_{window}",
            column_config={
                "now": st.column_config.NumberColumn(help="Articles in the current window"),
                "usual": st.column_config.NumberColumn(help="Average per previous window"),
                "score": st.column_config.ProgressColumn(
                    min_value=0,
                    max_value=1.0 if trend_df.empty else float(trend_df["score"].max()),
                    format="%.2f",
                ),
            },
        )

    options = list(dict.fromkeys(trend_df["keyword"].tolist() + top_df["keyword"].tolist()))
    if not options:
        return
    rows = event.selection.rows if event else []
    picked = trend_df.iloc[rows[0]]["keyword"] if rows else options[0]
    keyword = st.selectbox("Articles for keyword", options, index=options.index(picked))
    articles_table(keyword, since)


def stories_tab(window: str) -> None:
    length, _ = WINDOWS[window]
    stories = load_stories(int(length.total_seconds()))
    st.caption(
        f"News events of the last {window}: articles from at least two outlets whose "
        "headlines share two or more uncommon words. Biggest first; the headline shown is "
        "the most typical one."
    )
    if not stories:
        st.write("No story covered by several outlets in this window yet.")
        return
    for i, s in enumerate(stories):
        df = s["articles"]
        newest = df["published_at"].max().strftime("%m-%d %H:%M")
        with st.expander(
            f"**{df['title'].iloc[0]}**  \n{len(df)} articles · {s['sources']} sources · "
            f"latest {newest} KST",
            expanded=i == 0,
        ):
            st.caption("Keywords: " + " · ".join(s["keywords"][:10]))
            st.dataframe(
                df.sort_values("published_at", ascending=False),
                hide_index=True,
                width="stretch",
                column_config={
                    "published_at": st.column_config.DatetimeColumn(
                        "Published (KST)", format="MM-DD HH:mm"
                    ),
                    "source": "Source",
                    "title": st.column_config.TextColumn("Title", width="large"),
                    "url": st.column_config.LinkColumn("Link", display_text="open ↗"),
                },
            )


def search_tab() -> None:
    text = st.text_input("Search a keyword", placeholder="예: 탄핵, 반도체, AI").strip()
    if not text:
        st.write("Type a keyword (a noun, e.g. 반도체) to see how often it appears over time.")
        return

    matches = load_suggestions(text)
    names = [m["keyword"] for m in matches]
    if not names:
        st.warning(f"No keyword containing “{text}” has been collected yet.")
        return
    exact = text.upper() if text.upper() in names else text
    default = names.index(exact) if exact in names else 0
    keyword = st.radio(
        "Matching keywords (article count)",
        names,
        index=default,
        horizontal=True,
        format_func=lambda k: f"{k} ({next(m['articles'] for m in matches if m['keyword'] == k)})",
    )

    span = st.segmented_control("Range", ["24h", "7d", "30d"], default="7d") or "7d"
    since = (
        datetime.now(UTC)
        - {"24h": timedelta(days=1), "7d": timedelta(days=7), "30d": timedelta(days=30)}[span]
    )

    hourly = load_hourly(keyword, since)
    fig = px.line(
        hourly,
        x="hour",
        y="articles",
        markers=True,
        height=320,
        labels={"hour": "Hour (KST)", "articles": "Articles per hour"},
    )
    fig.update_layout(margin={"l": 0, "r": 0, "t": 10, "b": 0})
    st.plotly_chart(fig, width="stretch")
    articles_table(keyword, since)


# ---------- page ----------

window, min_count, smoothing = sidebar()
header()
tab_top, tab_stories, tab_search = st.tabs(["Top & trending", "Stories", "Keyword search"])
with tab_top:
    top_tab(window, min_count, smoothing)
with tab_stories:
    stories_tab(window)
with tab_search:
    search_tab()
st.caption(
    "Headlines, summaries and links from public RSS feeds only. "
    "Click a link to read the full article on the publisher's site."
)
