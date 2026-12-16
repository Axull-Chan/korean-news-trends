"""Public RSS feeds we collect from.

Every URL here was checked on 2026-12-16 and returned real articles.
We only read headline, summary, link and date from the feed: no full-text scraping.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Feed:
    source: str
    url: str
    # Google News "summaries" are just HTML lists of related headlines, so we skip them.
    use_summary: bool = True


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
]
