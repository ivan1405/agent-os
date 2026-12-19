# Build context: repository root. The module catalog is baked in at build time.
FROM ghcr.io/astral-sh/uv:0.13.17 AS uv

FROM python:3.13-slim-bookworm AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /src
COPY packages/service-kit packages/service-kit
COPY packages/auth packages/auth
COPY packages/messaging packages/messaging
COPY licensing/pyproject.toml licensing/uv.lock licensing/.python-version licensing/
COPY licensing/src licensing/src
WORKDIR /src/licensing
RUN uv sync --frozen --no-dev --no-editable

FROM python:3.13-slim-bookworm
COPY --from=build /app/.venv /app/.venv
COPY licensing/module.yaml licensing/alembic.ini /app/
COPY licensing/migrations /app/migrations
COPY contracts/modules/catalog.json /app/catalog.json
COPY contracts/auth/dev-accounts.json /app/dev-accounts.json
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1 \
    AGENTOS_MANIFEST=/app/module.yaml AGENTOS_CATALOG=/app/catalog.json \
    AGENTOS_DEV_ACCOUNTS=/app/dev-accounts.json
WORKDIR /app
USER 10001:10001
EXPOSE 8000
CMD ["agentos-licensing", "api"]
