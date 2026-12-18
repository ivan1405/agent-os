# Build context: repository root.
FROM ghcr.io/astral-sh/uv:0.13.17 AS uv

FROM python:3.13-slim-bookworm AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /src
COPY packages/service-kit packages/service-kit
COPY packages/auth packages/auth
COPY packages/messaging packages/messaging
COPY marketplace/pyproject.toml marketplace/uv.lock marketplace/
COPY marketplace/src marketplace/src
WORKDIR /src/marketplace
RUN uv sync --frozen --no-dev --no-editable

FROM python:3.13-slim-bookworm
COPY --from=build /app/.venv /app/.venv
COPY marketplace/module.yaml /app/module.yaml
COPY marketplace/migrations /app/migrations
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1 \
    AGENTOS_MODULE_MANIFEST=/app/module.yaml AGENTOS_MIGRATIONS_DIR=/app/migrations
USER 10001:10001
EXPOSE 8000
CMD ["agentos-marketplace", "api"]
