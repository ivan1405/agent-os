# Build context: repository root.
FROM ghcr.io/astral-sh/uv:0.13.17 AS uv

FROM python:3.13-slim-bookworm AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /src
COPY packages/service-kit packages/service-kit
COPY packages/auth packages/auth
COPY packages/messaging packages/messaging
COPY runtime/pyproject.toml runtime/uv.lock runtime/.python-version runtime/README.md runtime/
COPY runtime/src runtime/src
WORKDIR /src/runtime
RUN uv sync --frozen --no-dev --no-editable

FROM python:3.13-slim-bookworm
COPY --from=build /app/.venv /app/.venv
COPY runtime/module.yaml runtime/alembic.ini /app/
COPY runtime/migrations /app/migrations
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    AGENTOS_MANIFEST=/app/module.yaml \
    AGENTOS_ALEMBIC_CONFIG=/app/alembic.ini
WORKDIR /app
USER 10001:10001
EXPOSE 8000
CMD ["agentos-runtime", "api"]
