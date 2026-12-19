"""API tests with the database replaced by fakes (no Postgres needed)."""

import warnings
from datetime import UTC, datetime, timedelta

import pytest

with warnings.catch_warnings():
    warnings.simplefilter("ignore")
    from fastapi.testclient import TestClient

from web import api

NOW = datetime.now(UTC)


@pytest.fixture
def client(monkeypatch):
    q = api.queries
    monkeypatch.setattr(
        q, "overview", lambda: {"articles": 10, "sources": 2, "last_fetch": NOW, "last_24h": 7}
    )
    monkeypatch.setattr(
        q,
        "pipeline_status",
        lambda: {
            "updated_at": NOW,
            "last_message_at": NOW,
            "lag": 0,
            "dlq_total": 0,
            "processed_total": 884,
            "inserted_total": 30,
        },
    )
    monkeypatch.setattr(
        q,
        "source_freshness",
        lambda: [
            {"source": "yonhap", "last_new": NOW, "since": NOW - timedelta(days=1), "published": 50}
        ],
    )
    headlines = [
        {
            "id": i,
            "published_at": NOW - timedelta(minutes=i),
            "source": src,
            "title": title,
            "url": f"https://example.test/{i}",
        }
        for i, (src, title) in enumerate(
            [
                ("yonhap", "평택 위험물 창고 붕괴"),
                ("khan", "평택 창고 붕괴 2명 고립"),
                ("donga", "평택 위험물 창고서 선반 붕괴"),
            ]
            + [("mk", f"기타 소식 {n}호") for n in range(40)]
        )
    ]
    monkeypatch.setattr(q, "headlines", lambda since: headlines)
    monkeypatch.setattr(
        q,
        "window_counts",
        lambda secs, n_prev: {"평택": {0: 3}, "창고": {0: 3, 1: 1}, "날씨": {1: 2}},
    )
    # fetched every 10 minutes for the last 10 days: no sleep gaps
    monkeypatch.setattr(
        q, "fetch_times", lambda since: [NOW - timedelta(minutes=10 * i) for i in range(1440)]
    )
    monkeypatch.setattr(q, "sparklines", lambda kws, step, n: {k: [0] * (n - 1) + [3] for k in kws})
    monkeypatch.setattr(
        q,
        "keyword_hourly",
        lambda kw, since: [
            {"hour": NOW.replace(minute=0, second=0, microsecond=0), "article_count": 2}
        ],
    )
    monkeypatch.setattr(
        q,
        "keyword_articles",
        lambda kw, since: [
            {
                "published_at": NOW,
                "source": "khan",
                "title": "<b>평택</b>",
                "url": "https://example.test/x",
            }
        ],
    )
    monkeypatch.setattr(q, "keyword_suggestions", lambda text: [{"keyword": "평택", "articles": 3}])
    for fn in (
        api.overview,
        api.health,
        api.grouping,
        api.stories,
        api.story,
        api.trends,
        api.keyword,
        api.suggest,
    ):
        fn.cache_clear()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        yield TestClient(api.app)


def test_stories_groups_headlines_and_names_outlets(client):
    body = client.get("/api/stories?window=24h").json()
    assert body["headlines"] == 43
    (story,) = body["stories"]
    assert story["article_count"] == 3
    assert {s["name"] for s in story["sources"]} == {"연합뉴스", "경향신문", "동아일보"}
    assert story["first"] <= story["latest"]
    assert len(story["articles"]) == 3


def test_story_is_found_by_any_of_its_articles(client):
    lead = client.get("/api/stories").json()["stories"][0]
    for article in lead["articles"]:
        body = client.get("/api/story", params={"id": article["id"]}).json()
        assert body["story"]["id"] == lead["id"]
        assert body["story"]["article_count"] == 3
    assert "related" in body


def test_story_not_found_is_404(client):
    response = client.get("/api/story", params={"id": 10})  # 기타 소식: not in any story
    assert response.status_code == 404
    assert "not part of a story" in response.json()["detail"]


def _story(keywords, ids):
    return api.Story(keywords, ids, sources=2)


def test_related_stories_need_two_shared_keywords():
    articles = {
        i: {"id": i, "title": f"t{i}", "url": f"https://e.test/{i}", "source": "khan",
            "published_at": NOW}
        for i in range(1, 13)
    }  # fmt: skip
    this = _story(["탄핵", "조희대", "사의"], [1, 2, 3])
    g = {
        "by_id": articles,
        "df": {"탄핵": 6, "조희대": 3, "사의": 2, "헌재": 2, "필리핀": 1, "국회": 2},
        "stories": [
            this,
            _story(["헌재", "조희대", "탄핵"], [4, 5, 6]),  # shares 2: related
            _story(["필리핀", "탄핵"], [7, 8, 9]),  # shares only 탄핵: not related
            _story(["조희대", "사의", "국회"], [10, 11, 12]),  # shares the rarer 조희대 + 사의
        ],
    }
    related = api.related_stories(this, g)
    assert [r["id"] for r in related] == [10, 4]  # rarer shared words rank first
    assert related[0]["shared"] == ["조희대", "사의"]
    assert "articles" not in related[0]
    # stories holding articles of this one (the same event, grouped differently) are skipped
    assert [r["id"] for r in api.related_stories(this, g, exclude={11})] == [4]


def test_trends_returns_rising_top_and_sparklines(client):
    body = client.get("/api/trends?window=24h&min_count=3").json()
    assert [t["keyword"] for t in body["rising"]] == ["평택", "창고"]
    assert body["rising"][0]["spark"][-1] == 3
    assert {t["keyword"] for t in body["top"]} == {"평택", "창고", "날씨"}
    assert body["spark_step_seconds"] == 3 * 3600


def test_keyword_search_accepts_30_days(client):
    assert client.get("/api/keyword", params={"kw": "평택", "window": "30d"}).status_code == 200


def test_keyword_keeps_titles_as_plain_data(client):
    body = client.get("/api/keyword", params={"kw": "평택"}).json()
    assert body["articles"][0]["title"] == "<b>평택</b>"  # escaping is the front end's job
    assert body["articles"][0]["name"] == "경향신문"
    assert body["hourly"][0]["count"] == 2


def test_searching_an_abbreviation_finds_the_full_term(client, monkeypatch):
    asked = []
    monkeypatch.setattr(api.queries, "keyword_articles", lambda kw, since: asked.append(kw) or [])
    body = client.get("/api/keyword", params={"kw": "토허구역"}).json()
    assert body["keyword"] == "토지거래허가구역" and asked == ["토지거래허가구역"]


def test_typing_an_abbreviation_suggests_the_full_term(client, monkeypatch):
    stored = {"토허": 5, "토지거래허가구역": 37, "토지거래허가제": 14, "탄핵": 450}
    monkeypatch.setattr(
        api.queries,
        "keyword_suggestions",
        lambda text: [{"keyword": k, "articles": n} for k, n in stored.items() if text in k],
    )
    body = client.get("/api/suggest", params={"q": "토허"}).json()
    assert [s["keyword"] for s in body] == ["토지거래허가구역", "토지거래허가제", "토허"]
    assert len(client.get("/api/suggest", params={"q": "탄핵"}).json()) == 1


def test_health_and_overview(client):
    health = client.get("/api/health").json()
    assert health["level"] == "ok"
    assert (health["processed"], health["inserted"]) == (884, 30)
    assert client.get("/api/overview").json()["articles"] == 10


@pytest.mark.parametrize(
    "path",
    [
        "/api/stories?window=2h",
        "/api/trends?limit=0",
        "/api/trends?smoothing=0",
        "/api/keyword",
        "/api/keyword?kw=x&window=1h",
        "/api/suggest?q=",
        "/api/story",
        "/api/story?id=-1",
        "/api/story?id=1&window=30d",
    ],
)
def test_bad_parameters_are_rejected(client, path):
    assert client.get(path).status_code == 422


def test_front_end_is_served(client):
    page = client.get("/")
    assert page.status_code == 200 and "app.js" in page.text
    script = client.get("/app.js")
    assert script.status_code == 200
    assert script.headers["cache-control"] == "no-cache"  # updates show up without a hard reload
    again = client.get("/app.js", headers={"If-None-Match": script.headers["etag"]})
    assert again.status_code == 304


def test_cache_returns_same_result_until_cleared(monkeypatch):
    calls = []

    @api.cached(60)
    def f(x):
        calls.append(x)
        return x * 2

    assert f(2) == 4 and f(2) == 4 and calls == [2]
    f.cache_clear()
    f(2)
    assert calls == [2, 2]


def test_trends_skip_windows_that_were_slept_through(client, monkeypatch):
    # only the current window was collected: no earlier window to compare with
    recent = [NOW - timedelta(minutes=10 * i) for i in range(130)]
    monkeypatch.setattr(api.queries, "fetch_times", lambda since: recent)
    body = client.get("/api/trends?window=24h").json()
    assert body["windows_with_data"] == 0
    assert 0.9 < body["current_coverage"] < 1


def test_health_right_after_sleep_is_catching_up_not_down(client, monkeypatch):
    before = NOW - timedelta(hours=8)
    status = api.queries.pipeline_status() | {"updated_at": before, "last_message_at": before}
    monkeypatch.setattr(api.queries, "pipeline_status", lambda: status)
    monkeypatch.setattr(api, "awake_clock", api.AwakeClock(before))  # clock jumps 8 h
    body = client.get("/api/health").json()
    assert body["catching_up"] is True and body["level"] == "ok"
