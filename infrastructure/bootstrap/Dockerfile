# Build context: repository root.
FROM ghcr.io/astral-sh/uv:0.13.17 AS uv

FROM python:3.13-slim-bookworm AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /src
COPY packages/messaging packages/messaging
COPY infrastructure/bootstrap infrastructure/bootstrap
WORKDIR /src/infrastructure/bootstrap
RUN uv sync --frozen --no-dev --no-editable

FROM python:3.13-slim-bookworm
COPY --from=build /app/.venv /app/.venv
COPY contracts/modules/catalog.json /app/catalog.json
ENV PATH=/app/.venv/bin:$PATH AGENTOS_CATALOG=/app/catalog.json PYTHONUNBUFFERED=1
USER 10001:10001
CMD ["agentos-bootstrap", "--help"]
