# Phase 6 plan: finish, document, prove it works from a fresh clone

Status: built (2026-12-17), local only (no CI). Fresh-copy check passed.

The only Phase 6 commitment written in the repo is "Full README comes in Phase 6".
This plan treats Phase 6 as the finishing phase: close the loose ends from Phases 4–5,
document the project properly, and prove a stranger can run it from scratch.

## 1. Loose ends from Phases 4–5 (do first)

| Item | Why | Proposed fix |
|---|---|---|
| Integration test against real Kafka + Postgres | Promised in the Phase 5 plan, not written; the 17 Kafka tests use fakes | `tests/integration/`: publish 3 items + 1 malformed one to a test topic, run the consumer for a few seconds, assert rows in Postgres and 1 DLQ message. Skipped unless `make integration` (stack running) |
| Default secrets | `.env.example` ships `admin/admin` and a placeholder JWT secret | `make init`: creates `.env` from the example with random passwords and secret; refuses to overwrite an existing `.env` |
| DLQ count resets on consumer restart | Dashboard can turn green while bad messages still sit in the DLQ | Read the DLQ size from Kafka at consumer start (end offset − start offset) instead of counting in memory |
| Kafka's internal offsets topic has 50 partitions | Each reserves 20 MB of (empty) index space, so Docker reports the Kafka volume as 1.2 GB although only 1.5 MB is really used | `KAFKA_OFFSETS_TOPIC_NUM_PARTITIONS: 1` (one consumer group, one broker); explain sparse files in Troubleshooting |
| Airflow shares Postgres with the app | Drill 1 showed the scheduler crashes and pauses fetching while Postgres is down | **Document only** (separate DB server = ~100 MB more memory, not worth it locally); note in README "Limitations" |

## 2. Full README

- One-paragraph pitch and a screenshot of the dashboard.
- Architecture diagram (Mermaid, renders on GitHub): Airflow → Kafka → consumer → Postgres → Streamlit, plus the DLQ.
- Quick start: `make init && docker compose up -d`, URLs, first-run timing, disk/memory needs.
  Measured on 2026-12-17: **~2.3 GB RAM** in Docker (consumer 555 MB, mostly the
  Korean language model; Kafka 520 MB; Airflow 850 MB; the rest small) and **~4.5 GB disk**
  for images plus up to ~5 GB of build cache (`docker builder prune` reclaims it).
  Give Docker at least ~3 GB of memory (this Mac's Docker has 3.8 GB).
- How it works: fetching (one Airflow task per source, retries), messages, consumer (at-least-once, dedupe), keyword extraction (kiwipiepy), trend score (existing section).
- Design decisions, short "why" for each: Airflow per-source tasks, Kafka in between, at-least-once + idempotent writes, slim images, 127.0.0.1 ports.
- Operations: common `make` targets, reading the DLQ, reprocessing (reset consumer offsets), full reset that keeps vs. deletes data, troubleshooting (port in use, disk full, Docker memory).
- Failure drills: what was tested and the results, and how to repeat them.
- Limitations and possible next steps.
- Data note: headlines/summaries/links from public RSS only, no full-text scraping.

## 3. Prove it from a fresh clone

Clone the repo into a temporary folder, follow the README literally (`make init`,
`docker compose up -d`), wait for the first scheduled run, and check: articles in Postgres,
dashboard loads, Airflow UI shows a green run. Fix every step that needed knowledge not in
the README. Use different ports so it doesn't clash with the running stack, then delete
the temporary stack and its volumes (only the temporary ones).

## 4. Optional: CI

There is no Git remote yet. If you plan to push to GitHub: a GitHub Actions workflow
running lint, unit tests and `docker compose config` on every push (~1 min). The
integration test stays local (it needs the whole stack).

## Order and size

1 → 2 → 3 (→ 4). Roughly: loose ends 1–2 h, README 1 h, fresh-clone check 30 min.

## Questions for you

1. Is this what you had in mind for Phase 6, or did you plan something else (e.g. deploying
   it somewhere, more news sources, English translation of keywords)?
2. Will this go on GitHub (then CI and a LICENSE make sense), or stay local?
