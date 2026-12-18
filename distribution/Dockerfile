# Build context: repository root.
FROM ghcr.io/astral-sh/uv:0.13.17 AS uv

FROM python:3.13-slim-bookworm AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /src
COPY packages/auth packages/auth
COPY packages/messaging packages/messaging
COPY packages/service-kit packages/service-kit
COPY distribution/pyproject.toml distribution/uv.lock distribution/.python-version distribution/README.md distribution/
COPY distribution/src distribution/src
WORKDIR /src/distribution
RUN uv sync --frozen --no-dev --no-editable

FROM python:3.13-slim-bookworm
COPY --from=build /app/.venv /app/.venv
COPY distribution/module.yaml /app/module.yaml
COPY distribution/alembic.ini /app/alembic.ini
COPY distribution/migrations /app/migrations
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    AGENTOS_MANIFEST_PATH=/app/module.yaml \
    AGENTOS_MIGRATIONS_PATH=/app/migrations
WORKDIR /app
USER 10001:10001
EXPOSE 8000
CMD ["agentos-distribution", "api"]
