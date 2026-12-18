# Build context: repository root.
FROM ghcr.io/astral-sh/uv:0.13.17 AS uv

FROM python:3.13-slim-bookworm AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /src
COPY packages/service-kit packages/service-kit
COPY packages/auth packages/auth
COPY packages/messaging packages/messaging
COPY ingestion/pyproject.toml ingestion/uv.lock ingestion/.python-version ingestion/README.md ingestion/
COPY ingestion/src ingestion/src
WORKDIR /src/ingestion
RUN uv sync --frozen --no-dev --no-editable

FROM python:3.13-slim-bookworm
COPY --from=build /app/.venv /app/.venv
COPY ingestion/module.yaml /app/module.yaml
COPY ingestion/migrations /app/migrations
COPY ingestion/fixtures /app/fixtures
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1 \
    AGENTOS_MODULE_MANIFEST=/app/module.yaml \
    AGENTOS_INGESTION_MIGRATIONS=/app/migrations \
    AGENTOS_INGESTION_FIXTURES_DIR=/app/fixtures
USER 10001:10001
EXPOSE 8000
CMD ["agentos-ingestion", "api"]
