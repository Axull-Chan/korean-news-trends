# Official Airflow image + our project in its OWN virtualenv.
# Airflow and our app pin different versions of shared libraries (httpx, psycopg, ...).
# Separate environments mean neither can break the other: Airflow only runs
# /opt/news-venv/bin/news-ingest as a command.

FROM ghcr.io/astral-sh/uv:0.13.16 AS uv

# "slim" = Airflow core only (~1.4 GB instead of ~3.9 GB with every provider).
# We add back just the two extras we use: postgres (metadata DB driver) and fab (login UI).
FROM apache/airflow:slim-3.4.1-python3.12

COPY --from=uv /uv /usr/local/bin/uv

# Airflow's own extras, pinned with Airflow's official constraints file so they match
# exactly the library versions this Airflow release was tested with.
RUN pip install --no-cache-dir "apache-airflow[postgres,fab]==${AIRFLOW_VERSION}" \
    --constraint "https://raw.githubusercontent.com/apache/airflow/constraints-${AIRFLOW_VERSION}/constraints-3.12.txt"

USER root
RUN mkdir -p /opt/news /opt/news-venv && chown -R airflow:0 /opt/news /opt/news-venv
USER airflow

ENV UV_PROJECT_ENVIRONMENT=/opt/news-venv \
    UV_PYTHON_DOWNLOADS=never \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_CACHE_DIR=/tmp/uv-cache

WORKDIR /opt/news
COPY --chown=airflow:0 pyproject.toml uv.lock README.md ./
# --no-default-groups: runtime deps only (no dashboard, no dev tools)
RUN --mount=type=cache,target=/tmp/uv-cache,uid=50000 \
    uv sync --frozen --no-default-groups --no-install-project --python /usr/local/bin/python
COPY --chown=airflow:0 src ./src
COPY --chown=airflow:0 sql ./sql
COPY --chown=airflow:0 scripts/backup.sh scripts/restore_check.sh ./scripts/
RUN --mount=type=cache,target=/tmp/uv-cache,uid=50000 \
    uv sync --frozen --no-default-groups --python /usr/local/bin/python

WORKDIR /opt/airflow
