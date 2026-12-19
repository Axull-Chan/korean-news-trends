"""Recompute keywords for every stored article (after changing stopwords, extraction or
the HTML cleaner).

    news-rebuild-keywords

Keywords are derived only from each article's stored title and summary, so this can be
re-run any time; nothing is fetched again. Stored summaries are cleaned again first, so a
cleaner fix also repairs articles stored before it (text cut off by the old summary length
limit stays cut). Runs in batches, each in its own transaction.
"""

import logging

from db.connection import apply_schema, connect
from process.clean import strip_leftover_tags
from process.keywords import extract_keywords

log = logging.getLogger("rebuild")
BATCH = 500


def rebuild(conn) -> dict:
    before = conn.execute("SELECT count(*) FROM article_keywords").fetchone()[0]
    last_id, articles, recleaned = 0, 0, 0
    while True:
        rows = conn.execute(
            "SELECT id, title, summary FROM articles WHERE id > %s ORDER BY id LIMIT %s",
            (last_id, BATCH),
        ).fetchall()
        if not rows:
            break
        fixed = [
            (strip_leftover_tags(summary) or None, art_id)
            for art_id, _, summary in rows
            if summary and strip_leftover_tags(summary) != summary
        ]
        if fixed:
            fixed_by_id = {art_id: s for s, art_id in fixed}
            rows = [(i, t, fixed_by_id.get(i, s)) for i, t, s in rows]
        pairs = [
            (art_id, kw)
            for art_id, title, summary in rows
            for kw in extract_keywords(f"{title} {summary or ''}")
        ]
        ids = [r[0] for r in rows]
        with conn.transaction(), conn.cursor() as cur:
            cur.executemany("UPDATE articles SET summary = %s WHERE id = %s", fixed)
            cur.execute("DELETE FROM article_keywords WHERE article_id = ANY(%s)", (ids,))
            cur.executemany(
                "INSERT INTO article_keywords (article_id, keyword) VALUES (%s, %s)", pairs
            )
        articles += len(rows)
        recleaned += len(fixed)
        last_id = ids[-1]
        log.info("%d articles done", articles)
    after = conn.execute("SELECT count(*) FROM article_keywords").fetchone()[0]
    return {
        "articles": articles,
        "summaries_recleaned": recleaned,
        "keywords_before": before,
        "keywords_after": after,
    }


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    with connect() as conn:
        apply_schema(conn)
        conn.autocommit = True  # each batch commits on its own
        print(rebuild(conn))


if __name__ == "__main__":
    main()
