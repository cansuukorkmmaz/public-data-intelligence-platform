# syntax=docker/dockerfile:1.7
# One image for every application service (Dagster, API, dashboard, migrations);
# docker-compose.yml selects the process with `command`.

# ---------------------------------------------------------------------------- builder
FROM python:3.12-slim-bookworm AS builder

COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv

WORKDIR /app

# Dependencies first, so this layer is cached until uv.lock changes.
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-install-project

COPY README.md ./
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-editable

# ---------------------------------------------------------------------------- runtime
FROM python:3.12-slim-bookworm AS runtime

LABEL org.opencontainers.image.title="public-data-intelligence-platform" \
      org.opencontainers.image.description="Open data ingestion, ELT, orchestration and serving" \
      org.opencontainers.image.licenses="MIT"

RUN groupadd --system --gid 1000 app \
 && useradd --system --uid 1000 --gid app --home-dir /app --shell /usr/sbin/nologin app

ENV PATH="/app/.venv/bin:${PATH}" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PDIP_LOG_FORMAT=json \
    PDIP_DBT_PROJECT_DIR=/app/dbt \
    DAGSTER_HOME=/opt/dagster/home

WORKDIR /app

COPY --from=builder /app/.venv /app/.venv
COPY dbt ./dbt
COPY dashboard ./dashboard
COPY docker/dagster.yaml /opt/dagster/home/dagster.yaml
COPY docker/workspace.yaml /opt/dagster/workspace.yaml

# Pre-compile the dbt manifest that Dagster reads at import time. The password is a
# throwaway value: parsing never connects to the database and nothing is persisted.
RUN PDIP_DB_PASSWORD=unused-at-build-time \
    dbt parse --project-dir dbt --profiles-dir dbt --quiet \
 && chown -R app:app /app/dbt /opt/dagster

USER 1000:1000

EXPOSE 3000 8000 8501
CMD ["pdip", "--help"]
