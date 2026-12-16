# Korean News Trend Tracker

Collects Korean news headlines from public RSS feeds, extracts nouns, and finds spiking topics.
(Work in progress. Full README comes in Phase 6.)

## Quick start

Needs Docker, Python 3.11/3.12 and [uv](https://docs.astral.sh/uv/).

```bash
cp .env.example .env      # then set a password
make setup                # install Python deps
make up                   # start Postgres
make ingest               # fetch RSS -> clean -> dedupe -> nouns -> Postgres
make top                  # top 20 keywords
make dashboard            # http://localhost:8501
```

Only headlines, summaries and links from public RSS feeds are stored. No full-text scraping.

## Trend score

```
score = (articles in current window + smoothing) / (average of previous N windows + smoothing)
```

1.0 means a keyword is at its usual level; 3.0 means three times usual. Smoothing keeps a word
that goes from 0 to 1 mention from looking infinitely "hot", and a minimum count hides noise.
Windows: 1h vs. previous 24h, 24h vs. previous 7 days, 7d vs. previous 4 weeks.
