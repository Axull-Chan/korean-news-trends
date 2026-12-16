# Korean News Trend Tracker

Collects Korean news headlines from public RSS feeds, extracts nouns, and finds spiking topics.
(Work in progress. Full README comes in Phase 6.)

## Quick start

Needs only Docker.

```bash
cp .env.example .env      # change the password if you like
docker compose up         # Postgres + one ingestion run + dashboard
```

Open http://localhost:8501. The first build takes ~2 minutes.

What runs:

| Service     | What it does                                        |
|-------------|-----------------------------------------------------|
| `postgres`  | Stores articles and keywords (data kept in a volume) |
| `ingest`    | Fetches all feeds once, then exits                   |
| `dashboard` | Streamlit app on port 8501                           |

### Local development (optional)

Needs Python 3.11/3.12 and [uv](https://docs.astral.sh/uv/).

```bash
make setup        # install deps into .venv
make db           # start only Postgres
make ingest       # run ingestion on your machine
make dashboard    # run Streamlit on your machine
make test lint    # tests and linter
make top          # top 20 keywords in SQL
```

## Trend score

```
score = (articles in current window + smoothing) / (average of previous N windows + smoothing)
```

1.0 means a keyword is at its usual level; 3.0 means three times usual. Smoothing keeps a word
that goes from 0 to 1 mention from looking infinitely "hot", and a minimum count hides noise.
Windows: 1h vs. previous 24h, 24h vs. previous 7 days, 7d vs. previous 4 weeks.
