.PHONY: setup up db down logs ingest ingest-direct consume dlq ingest-docker top counts dashboard test lint fmt psql

PSQL = docker compose exec -T postgres sh -c 'psql -U "$$POSTGRES_USER" -d "$$POSTGRES_DB"'

setup:            ## install Python deps into .venv
	uv sync

up:               ## build and start everything (Postgres, one-off ingest, dashboard)
	docker compose up -d --build --wait postgres dashboard
	docker compose run --rm ingest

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

lint:
	uv run ruff check . && uv run ruff format --check .

fmt:
	uv run ruff check --fix . && uv run ruff format .

dashboard:        ## Streamlit dashboard on http://localhost:8501
	uv run streamlit run src/dashboard/app.py
