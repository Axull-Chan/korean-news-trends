# One image for every Python service (ingest, the Kafka consumer, the web UI).
# docker-compose.yml picks what to run with `command:`.

FROM ghcr.io/astral-sh/uv:0.13.16 AS uv

FROM python:3.12.16-slim-trixie

COPY --from=uv /uv /usr/local/bin/uv

ENV PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH"

WORKDIR /app

# 1) Dependencies only (runtime + web group, no dev tools). This layer is cached
#    until pyproject.toml / uv.lock change, so editing code does not re-download
#    kiwipiepy, fastapi, etc. uv's download cache lives in a build cache mount,
#    not in the image (that alone saved ~1 GB).
COPY pyproject.toml uv.lock README.md ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project

# 2) Our code
COPY src ./src
COPY sql ./sql
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev

# Don't run as root inside the container
RUN useradd --create-home --uid 10001 app
USER app

CMD ["news-ingest"]
