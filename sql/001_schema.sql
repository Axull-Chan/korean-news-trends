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
-- Finds the same summary stored earlier under another URL (cross-batch dedupe)
CREATE INDEX IF NOT EXISTS idx_articles_source_summary_md5
    ON articles (source, md5(summary)) WHERE summary IS NOT NULL;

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

-- Written by the Kafka consumer (Phase 5), shown in the dashboard's pipeline panel.
CREATE TABLE IF NOT EXISTS pipeline_status (
    consumer        TEXT PRIMARY KEY,
    updated_at      TIMESTAMPTZ NOT NULL,
    last_message_at TIMESTAMPTZ,          -- last time a batch arrived
    lag             BIGINT,               -- messages waiting in Kafka (NULL = unknown)
    processed_total BIGINT NOT NULL,      -- since the consumer last started
    inserted_total  BIGINT NOT NULL,
    dlq_total       BIGINT                -- messages in the DLQ topic now (NULL = unknown)
);
-- Tables created before dlq_total became nullable
ALTER TABLE pipeline_status ALTER COLUMN dlq_total DROP NOT NULL;
