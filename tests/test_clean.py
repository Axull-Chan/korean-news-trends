from datetime import UTC, datetime

from ingest.fetch import RawArticle
from process.clean import clean_article, clean_text, dedupe_by_url, normalize_url

NOW = datetime(2026, 12, 16, tzinfo=UTC)


def test_clean_text_strips_html_and_entities():
    assert clean_text("<p>삼성 &amp; <b>LG</b>&nbsp;발표</p>\n\n") == "삼성 & LG 발표"
    assert clean_text(None) == ""


def test_normalize_url_drops_tracking_params_and_fragment():
    a = normalize_url("HTTPS://Example.co.kr/a/1/?utm_source=rss&id=5#top")
    b = normalize_url("https://example.co.kr/a/1?id=5")
    assert a == b == "https://example.co.kr/a/1?id=5"


def test_google_news_title_suffix_removed():
    raw = RawArticle("google_news", "정부 발표 - 연합뉴스", None, "https://n.google.com/x", None)
    assert clean_article(raw, NOW).title == "정부 발표"


def test_missing_date_falls_back_to_fetch_time():
    raw = RawArticle("s", "제목", "", "https://e.kr/1", None)
    article = clean_article(raw, NOW)
    assert article.published_at == NOW
    assert article.summary is None


def test_future_date_becomes_fetch_time():
    from datetime import timedelta

    ahead = RawArticle("kmib", "제목", None, "https://e.kr/1", NOW + timedelta(hours=23))
    assert clean_article(ahead, NOW).published_at == NOW
    # a feed clock a few minutes fast is left alone
    slightly = RawArticle("s", "제목", None, "https://e.kr/1", NOW + timedelta(minutes=5))
    assert clean_article(slightly, NOW).published_at == NOW + timedelta(minutes=5)


def test_empty_title_is_dropped():
    assert clean_article(RawArticle("s", " <b></b> ", None, "https://e.kr/1", None), NOW) is None


def test_only_web_links_are_kept():
    for url in ["javascript:alert(1)", " JavaScript:alert(1)", "data:text/html,x", "/news/1", ""]:
        assert clean_article(RawArticle("s", "제목", None, url, None), NOW) is None, url
    assert (
        clean_article(RawArticle("s", "제목", None, "HTTP://e.kr/1", None), NOW).url
        == "http://e.kr/1"
    )


def test_dedupe_keeps_first_per_url():
    a1 = clean_article(RawArticle("yonhap", "A", None, "https://e.kr/1?utm_source=x", None), NOW)
    a2 = clean_article(RawArticle("yonhap", "A again", None, "https://e.kr/1", None), NOW)
    a3 = clean_article(RawArticle("yonhap", "B", None, "https://e.kr/2", None), NOW)
    assert [a.title for a in dedupe_by_url([a1, a2, a3])] == ["A", "B"]


def test_double_escaped_entities_are_decoded():
    assert clean_text("중경상을 입었다.&amp;nbsp; 이 가운데") == "중경상을 입었다. 이 가운데"


def test_escaped_html_is_stripped_too():
    escaped = (
        "&lt;center&gt; &lt;img src=&quot;https://x/1.jpg&quot;&gt; &lt;/center&gt; 본문 &amp; 끝"
    )
    assert clean_text(escaped) == "본문 & 끝"
    assert clean_text("3 &lt; 5 그리고 7 &gt; 2") == "3 < 5 그리고 7 > 2"  # not tags: kept
    assert (
        clean_text("영화 &lt;Avatar&gt;와 &lt;파친코&gt;") == "영화 <Avatar>와 <파친코>"
    )  # titles kept


def test_leftover_tags_are_stripped_from_stored_text_but_titles_kept():
    from process.clean import strip_leftover_tags

    stored = '<center> <img src="https://x/1.jpg"> </center> <figure class="image">본문</figure>'
    assert strip_leftover_tags(stored) == "본문"
    assert strip_leftover_tags("작가 <파친코>와 <Avatar>") == "작가 <파친코>와 <Avatar>"
    assert strip_leftover_tags("교체했다. &nbsp; 제주항") == "교체했다. 제주항"  # escaped twice
    assert strip_leftover_tags('사고 현장. <img src="https://x/1') == "사고 현장."  # cut-off tag


def test_strip_byline_removes_dateline_and_reporter():
    from process.clean import strip_byline

    assert strip_byline("(서울=연합뉴스) 박재하 조다운 기자 = 정부는 16일") == "정부는 16일"
    assert strip_byline("[OSEN=아산, 이대선 기자] 16일 경기가") == "16일 경기가"
    assert strip_byline("(서울=연합뉴스) 16일 금리가") == "16일 금리가"
    assert strip_byline("평범한 (괄호) 문장") == "평범한 (괄호) 문장"


def test_photo_posts_are_dropped():
    for title in ["[사진]최윤아 감독,'승리하자'", "[포토] 경기 장면", "【화보】 무대"]:
        assert clean_article(RawArticle("chosun", title, None, "https://e.kr/p", None), NOW) is None
    assert clean_article(RawArticle("s", "사진전 개막", None, "https://e.kr/q", None), NOW)


def test_dedupe_by_summary_same_source_long_text_only():
    from process.clean import dedupe_by_summary

    long = "가" * 60

    def mk(src, url, summary):
        return clean_article(RawArticle(src, "t", summary, url, None), NOW)

    articles = [
        mk("chosun", "https://e.kr/1", long),
        mk("chosun", "https://e.kr/2", long),  # same source + same long summary -> dropped
        mk("donga", "https://e.kr/3", long),  # other source -> kept
        mk("chosun", "https://e.kr/4", "짧은 요약"),
        mk("chosun", "https://e.kr/5", "짧은 요약"),  # short summaries can repeat by chance
    ]
    kept = [a.url for a in dedupe_by_summary(articles)]
    assert kept == ["https://e.kr/1", "https://e.kr/3", "https://e.kr/4", "https://e.kr/5"]
