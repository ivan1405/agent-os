# Build context: repository root.
FROM ghcr.io/astral-sh/uv:0.13.17 AS uv

FROM python:3.13-slim-bookworm AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /src
COPY packages/service-kit packages/service-kit
COPY packages/auth packages/auth
COPY identity/pyproject.toml identity/uv.lock identity/.python-version identity/
COPY identity/src identity/src
WORKDIR /src/identity
RUN uv sync --frozen --no-dev --no-editable

FROM python:3.13-slim-bookworm
COPY --from=build /app/.venv /app/.venv
COPY identity/module.yaml identity/alembic.ini /app/
COPY identity/migrations /app/migrations
COPY contracts/auth/dev-accounts.json /app/dev-accounts.json
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1 \
    AGENTOS_MANIFEST=/app/module.yaml AGENTOS_DEV_ACCOUNTS=/app/dev-accounts.json
WORKDIR /app
USER 10001:10001
EXPOSE 8000
CMD ["agentos-identity", "api"]
