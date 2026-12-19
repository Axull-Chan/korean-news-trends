.PHONY: alerts-install alerts-uninstall alerts-test alerts-log web init backup restore-check integration rebuild-keywords setup up db down logs ingest ingest-direct consume dlq ingest-docker top counts test lint fmt psql

PSQL = docker compose exec -T postgres sh -c 'psql -U "$$POSTGRES_USER" -d "$$POSTGRES_DB"'

init:             ## create .env with random passwords (never overwrites an existing one)
	python3 scripts/init_env.py

setup:            ## install Python deps into .venv
	uv sync

up:               ## build and start everything; Airflow fetches every 10 minutes
	docker compose up -d --build

db:               ## start only Postgres (for running Python on your machine)
	docker compose up -d --wait postgres

logs:
	docker compose logs -f --tail=50

down:             ## stop containers (data volume is kept)
	docker compose down

ingest:           ## fetch on your machine and publish to Kafka (needs the stack running)
	uv run news-ingest

ingest-direct:    ## fetch and write straight to Postgres, no Kafka (needs `make db`)
	uv run news-ingest --direct

consume:          ## run the Kafka consumer on your machine (stop the container one first)
	uv run news-consume

backup:           ## back up both databases to ./backups now (also runs nightly in Airflow)
	docker compose exec airflow-scheduler bash /opt/news/scripts/backup.sh

restore-check:    ## restore the newest backup into a throwaway database and compare counts
	docker compose exec airflow-scheduler bash /opt/news/scripts/restore_check.sh

rebuild-keywords: ## recompute stored keywords (after editing stopwords or the cleaner), no refetch
	docker compose run --rm --no-deps ingest news-rebuild-keywords

dlq:              ## show messages the consumer could not process
	docker compose exec kafka /opt/kafka/bin/kafka-console-consumer.sh --bootstrap-server kafka:9092 \
	  --topic news.raw.dlq --from-beginning --timeout-ms 5000 --formatter-property print.headers=true

ingest-docker:    ## run ingestion in a container
	docker compose run --rm ingest

top:              ## top 20 keywords
	$(PSQL) < sql/queries/top_keywords.sql

counts:           ## article totals per source
	echo "SELECT source, count(*) FROM articles GROUP BY 1 ORDER BY 2 DESC; \
	      SELECT count(*) AS total_articles, count(DISTINCT url) AS distinct_urls FROM articles;" | $(PSQL)

psql:             ## interactive SQL shell
	docker compose exec postgres sh -c 'psql -U "$$POSTGRES_USER" -d "$$POSTGRES_DB"'

test:
	uv run pytest -q

integration:      ## end-to-end test against the running stack's Kafka and Postgres
	uv run pytest -q -m integration

lint:
	uv run ruff check . && uv run ruff format --check .

fmt:
	uv run ruff check --fix . && uv run ruff format .

web:              ## news UI + API on http://localhost:8000 (stop the web container first)
	uv run uvicorn web.api:app --port 8000 --reload


alerts-install:   ## macOS notifications: check the pipeline every minute (also after login)
	uv run python -m alerts.check install

alerts-uninstall: ## stop the checks and notifications
	uv run python -m alerts.check uninstall

alerts-test:      ## send one test notification
	uv run python -m alerts.check --test

alerts-log:       ## notifications sent so far
	@tail -n 20 .alerts/alerts.log 2>/dev/null || echo "No alerts sent yet."
