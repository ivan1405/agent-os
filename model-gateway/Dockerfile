# Build context: repository root.
FROM ghcr.io/astral-sh/uv:0.13.17 AS uv

FROM python:3.13-slim-bookworm AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /src
COPY packages/service-kit packages/service-kit
COPY packages/auth packages/auth
COPY model-gateway/pyproject.toml model-gateway/uv.lock model-gateway/README.md model-gateway/
COPY model-gateway/src model-gateway/src
WORKDIR /src/model-gateway
RUN uv sync --frozen --no-dev --no-editable

FROM python:3.13-slim-bookworm
COPY --from=build /app/.venv /app/.venv
COPY model-gateway/module.yaml /app/module.yaml
ENV PATH=/app/.venv/bin:$PATH AGENTOS_MANIFEST=/app/module.yaml PYTHONUNBUFFERED=1
WORKDIR /app
USER 10001:10001
EXPOSE 8000
CMD ["agentos-model-gateway", "api"]
