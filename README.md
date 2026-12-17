# Korean News Trend Tracker

Collects Korean news headlines from public RSS feeds, extracts nouns, and finds spiking topics.
(Work in progress. Full README comes in Phase 6.)

## Quick start

Needs only Docker.

```bash
cp .env.example .env      # change the password if you like
docker compose up -d      # everything below; Airflow fetches every 10 minutes
```

Dashboard: http://localhost:8501 · Airflow: http://localhost:8080 (login in `.env`).
The first build takes a few minutes. All ports listen on 127.0.0.1 only.

```
Airflow (every 10 min, one task per source)  ->  Kafka news.raw  ->  consumer  ->  Postgres  ->  dashboard
                                                       |
                                     unprocessable ->  news.raw.dlq
```

| Service      | What it does                                                         |
|--------------|----------------------------------------------------------------------|
| `postgres`   | Articles, keywords, pipeline status (and Airflow's own database)     |
| `airflow-*`  | Schedules fetching; a failing feed only fails and retries its own task |
| `kafka`      | Holds raw feed items for 24 h, so nothing is lost if Postgres is down |
| `consumer`   | Cleans, dedupes, extracts keywords, writes to Postgres               |
| `dashboard`  | Streamlit app; sidebar "Pipeline health" shows consumer lag and DLQ  |
| `ingest`     | Manual one-off fetch: `docker compose run --rm ingest`               |

Useful: `make dlq` shows messages the consumer rejected, `make logs` follows all logs.

### Local development (optional)

Needs Python 3.11/3.12 and [uv](https://docs.astral.sh/uv/).

```bash
make setup        # install deps into .venv
make db           # start only Postgres
make ingest       # fetch on your machine, publish to Kafka (stack running)
make ingest-direct # fetch and write straight to Postgres, no Kafka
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
