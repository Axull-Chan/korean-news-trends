# Phase 5 plan: Kafka between fetching and processing

Status: built (2026-12-17). Failure drills passed: Postgres down 5 min, consumer stopped,
malformed messages -> DLQ.

## Goal

Today one Airflow task does everything for a source: fetch RSS → clean → dedupe →
extract keywords → write to Postgres. Phase 5 splits that in two with Kafka in between:

```
Airflow (every 10 min)                Kafka                     consumer service (always on)
ingest_source[donga] ──publish──▶  topic news.raw  ──read──▶  clean → dedupe → keywords → Postgres
ingest_source[yonhap] ─publish──▶   (6 partitions,             │
...                                  key = source)              └─ bad message ──▶ news.raw.dlq
```

Why this is worth it:
- **Fetching stays fast and simple.** An Airflow task only downloads and publishes. Slow
  keyword extraction (kiwipiepy) no longer counts against the 3-minute task timeout.
- **Postgres downtime doesn't lose news.** Articles wait in Kafka (kept 24 h) and the
  consumer catches up when the database is back.
- **Reprocessing is possible.** Improve stopwords or the cleaner, reset the consumer
  offset, and rebuild keywords from the last 24 h of raw articles without refetching.

## Decisions (recommended choice first)

1. **Where to split:** Airflow publishes *raw* feed items; the consumer does all
   cleaning and keyword work. (Alternative: clean in Airflow, publish cleaned items.
   Simpler consumer, but loses the reprocessing benefit.)
2. **Kafka image:** `apache/kafka:4.4.0` (official, 240 MB), single node in KRaft mode
   (no ZooKeeper). Heap capped at 512 MB; Docker currently has 4 GB for everything.
3. **Python client:** `confluent-kafka==2.16.2` (wraps librdkafka; ships wheels, so no
   compiler needed in the slim images).
4. **Delivery:** at-least-once. The consumer commits its Kafka offset only *after* the
   Postgres commit. A duplicate delivery is harmless because `articles.url` is UNIQUE and
   inserts already skip existing rows.
5. **Bad messages:** after 3 failed attempts a message goes to `news.raw.dlq` with the
   error attached, and the consumer moves on instead of getting stuck.
6. **Fallback:** keep `news-ingest --direct` (today's behaviour) for local dev and tests
   without Kafka.

## Disk and memory budget

| Item | Disk | Memory |
|---|---|---|
| Kafka image | 0.25 GB | ~0.6 GB (512 MB heap) |
| Kafka data: 24 h retention, 512 MB cap per topic | ≤ 1 GB | — |
| Consumer (reuses the app image) | 0 | ~0.3 GB (kiwipiepy model) |

Fits comfortably in the 16 GB free disk. Memory is the tighter one; I'll measure the whole
stack after the Phase 4 soak and before adding Kafka.

## Steps

1. Kafka service in Compose (KRaft, 127.0.0.1 only, healthcheck, data volume, retention
   limits) plus a one-shot `kafka-init` that creates `news.raw` and `news.raw.dlq`.
2. Message format: one JSON message per raw feed item, with a `schema_version` field,
   key = source. Unit tests for encode/decode.
3. Producer: `news-ingest --source X` publishes instead of writing to Postgres; fails the
   Airflow task if Kafka doesn't acknowledge (so Airflow retries).
4. Consumer: `news-consume` service. Batches up to 200 messages or 2 s, processes, writes,
   commits offsets. Graceful shutdown on SIGTERM. Cross-batch summary dedupe checks
   Postgres instead of only the current batch.
5. Tests: unit tests with a fake consumer; one integration test against real Kafka in
   Compose (skipped when Kafka isn't running).
6. Failure drills, like the Phase 4 donga test:
   - stop Postgres for 5 min → nothing lost, consumer catches up;
   - stop the consumer → messages pile up, then drain;
   - publish a malformed message → it lands in the DLQ, the rest keep flowing.
7. Dashboard: small "pipeline health" panel (consumer lag, last message time, DLQ count).
8. Update README, commit.

## Open questions

- Is 24 h of raw history in Kafka enough for reprocessing, or keep 7 days (more disk)?
- Should the dashboard's pipeline panel be visible to everyone, or behind a toggle?
