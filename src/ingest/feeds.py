"""Public RSS feeds we collect from.

Every URL here was checked (the first ten outlets on 2026-12-16, the rest on 2026-12-17)
and returned real articles. Not every outlet has a usable feed: KBS, YTN, 중앙일보,
한국일보 and 뉴스1 publish none we could find; MBC's lists radio bulletins, JTBC's is stale.
We only read headline, summary, link and date from the feed: no full-text scraping.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Feed:
    source: str
    url: str
    # Google News "summaries" are just HTML lists of related headlines, so we skip them.
    use_summary: bool = True
    # The feed writes Korean time but labels it GMT (dates come out 9 h in the future).
    dates_are_kst: bool = False


FEEDS: list[Feed] = [
    Feed("yonhap", "https://www.yna.co.kr/rss/news.xml"),
    Feed("yonhap", "https://www.yna.co.kr/rss/politics.xml"),
    Feed("yonhap", "https://www.yna.co.kr/rss/economy.xml"),
    Feed("yonhap", "https://www.yna.co.kr/rss/society.xml"),
    Feed("yonhap_tv", "https://www.yonhapnewstv.co.kr/browse/feed/"),
    Feed("google_news", "https://news.google.com/rss?hl=ko&gl=KR&ceid=KR:ko", use_summary=False),
    Feed("hankyoreh", "https://www.hani.co.kr/rss/"),
    Feed("khan", "https://www.khan.co.kr/rss/rssdata/total_news.xml"),
    Feed("donga", "https://rss.donga.com/total.xml"),
    Feed("chosun", "https://www.chosun.com/arc/outboundfeeds/rss/?outputType=xml"),
    Feed("mk", "https://www.mk.co.kr/rss/30000001/"),
    Feed("hankyung", "https://www.hankyung.com/feed/all-news"),
    Feed("sbs", "https://news.sbs.co.kr/news/SectionRssFeed.do?sectionId=01&plink=RSSREADER"),
    # added 2026-12-17
    Feed("newsis", "https://www.newsis.com/RSS/sokbo.xml"),  # wire service, ~600 a day
    Feed("seoul", "https://www.seoul.co.kr/xml/rss/google_flash_seoul.xml"),
    Feed("seoul", "https://www.seoul.co.kr/xml/rss/google_top.xml"),
    Feed("nocut", "https://rss.nocutnews.co.kr/nocutnews.xml", dates_are_kst=True),  # CBS
    # 국민일보 dates its next-day print-edition articles (online from ~18:30 KST) with the
    # paper's date, a day ahead; process/clean.py replaces such future dates with fetch time
    Feed("kmib", "https://www.kmib.co.kr/rss/data/kmibRssAll.xml"),
    Feed("segye", "https://www.segye.com/Articles/RSSList/segye_recent.xml"),
]
