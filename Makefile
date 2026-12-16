.PHONY: setup up down ingest top counts dashboard test lint fmt psql

PSQL = docker compose exec -T postgres sh -c 'psql -U "$$POSTGRES_USER" -d "$$POSTGRES_DB"'

setup:            ## install Python deps into .venv
	uv sync

up:               ## start Postgres and wait until it is healthy
	docker compose up -d --wait postgres

down:             ## stop containers (data volume is kept)
	docker compose down

ingest:           ## fetch RSS -> clean -> dedupe -> nouns -> Postgres
	uv run news-ingest

top:              ## top 20 keywords
	$(PSQL) < sql/queries/top_keywords.sql

counts:           ## article totals per source
	echo "SELECT source, count(*) FROM articles GROUP BY 1 ORDER BY 2 DESC; \
	      SELECT count(*) AS total_articles, count(DISTINCT url) AS distinct_urls FROM articles;" | $(PSQL)

psql:             ## interactive SQL shell
	docker compose exec postgres sh -c 'psql -U "$$POSTGRES_USER" -d "$$POSTGRES_DB"'

test:
	uv run pytest -q

lint:
	uv run ruff check . && uv run ruff format --check .

fmt:
	uv run ruff check --fix . && uv run ruff format .

dashboard:        ## Streamlit dashboard on http://localhost:8501
	uv run streamlit run src/dashboard/app.py
