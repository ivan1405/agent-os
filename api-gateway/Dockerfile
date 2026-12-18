# Build context: repository root. The module catalog (route table) is baked in at build time.
FROM ghcr.io/astral-sh/uv:0.13.17 AS uv

FROM python:3.13-slim-bookworm AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /src
COPY packages/service-kit packages/service-kit
COPY packages/auth packages/auth
COPY api-gateway/pyproject.toml api-gateway/uv.lock api-gateway/.python-version api-gateway/
COPY api-gateway/src api-gateway/src
WORKDIR /src/api-gateway
RUN uv sync --frozen --no-dev --no-editable

FROM python:3.13-slim-bookworm
COPY --from=build /app/.venv /app/.venv
COPY api-gateway/module.yaml /app/module.yaml
COPY contracts/modules/catalog.json /app/catalog.json
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1 AGENTOS_CATALOG=/app/catalog.json
WORKDIR /app
USER 10001:10001
EXPOSE 8000
CMD ["agentos-api-gateway", "api"]
