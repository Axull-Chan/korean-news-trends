# Korean News Trend Tracker

Collects Korean news headlines from public RSS feeds, extracts nouns, and finds spiking topics.
(Work in progress. Full README comes in Phase 6.)

## Quick start (Phase 1)

Needs Docker, Python 3.11/3.12 and [uv](https://docs.astral.sh/uv/).

```bash
cp .env.example .env      # then set a password
make setup                # install Python deps
make up                   # start Postgres
make ingest               # fetch RSS -> clean -> dedupe -> nouns -> Postgres
make top                  # top 20 keywords
```

Only headlines, summaries and links from public RSS feeds are stored. No full-text scraping.
