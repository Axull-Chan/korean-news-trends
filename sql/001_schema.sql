-- Safe to run many times (IF NOT EXISTS / OR REPLACE).

CREATE TABLE IF NOT EXISTS articles (
    id           BIGSERIAL PRIMARY KEY,
    source       TEXT        NOT NULL,
    title        TEXT        NOT NULL,
    summary      TEXT,
    url          TEXT        NOT NULL UNIQUE,   -- dedupe key (normalized URL)
    published_at TIMESTAMPTZ NOT NULL,          -- falls back to fetch time if the feed has no date
    fetched_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_articles_published_at ON articles (published_at);

CREATE TABLE IF NOT EXISTS article_keywords (
    article_id BIGINT NOT NULL REFERENCES articles (id) ON DELETE CASCADE,
    keyword    TEXT   NOT NULL,
    UNIQUE (article_id, keyword)
);

CREATE INDEX IF NOT EXISTS idx_article_keywords_keyword ON article_keywords (keyword);

-- How many distinct articles mentioned each keyword, per hour.
-- Trend scores (Phase 2) are built on top of this.
CREATE OR REPLACE VIEW keyword_hourly_counts AS
SELECT
    date_trunc('hour', a.published_at) AS hour,
    k.keyword,
    count(*)                           AS article_count
FROM article_keywords k
JOIN articles a ON a.id = k.article_id
GROUP BY 1, 2;
