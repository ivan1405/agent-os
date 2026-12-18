# Build context: repository root.
FROM ghcr.io/astral-sh/uv:0.13.17 AS uv

FROM python:3.13-slim-bookworm AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /src
COPY packages/auth packages/auth
COPY packages/messaging packages/messaging
COPY packages/service-kit packages/service-kit
COPY observability/pyproject.toml observability/uv.lock observability/.python-version observability/
COPY observability/src observability/src
WORKDIR /src/observability
RUN uv sync --frozen --no-dev --no-editable

FROM python:3.13-slim-bookworm
COPY --from=build /app/.venv /app/.venv
COPY observability/module.yaml observability/alembic.ini /app/
COPY observability/migrations /app/migrations
WORKDIR /app
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1 \
    AGENTOS_MODULE_MANIFEST=/app/module.yaml AGENTOS_ALEMBIC_INI=/app/alembic.ini
USER 10001:10001
EXPOSE 8000
CMD ["agentos-observability", "api"]
