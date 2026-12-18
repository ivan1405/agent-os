# Agent OS developer commands. Docker Compose 2.30+ and uv are required.
COMPOSE := docker compose $(if $(SOURCES),-f compose.yaml -f ingestion/compose.sources.yaml)
PROJECTS := $(sort $(dir $(wildcard */pyproject.toml packages/*/pyproject.toml infrastructure/*/pyproject.toml)))

.PHONY: help up down reset ps catalog check-catalog check

help:
	@echo "make up | down | reset | ps | catalog | check-catalog | check"

up: .env      ## start Core (add PROFILES="finops ingestion" or PROFILES="*"; SOURCES=1 adds real ingestion roots)
	$(COMPOSE) $(foreach p,$(PROFILES),--profile "$(p)") up -d --build --wait

down:
	$(COMPOSE) --profile "*" down

reset:         ## stop and delete all local data and generated secrets
	$(COMPOSE) --profile "*" down -v

ps:
	$(COMPOSE) --profile "*" ps -a

catalog:
	uv run infrastructure/scripts/catalog.py --write

check-catalog:
	uv run infrastructure/scripts/catalog.py --check-catalog

check: check-catalog  ## lint, type-check and test every Python project
	@set -e; for project in $(PROJECTS); do \
		echo "== $$project"; \
		(cd $$project && uv run ruff format --check . && uv run ruff check . && uv run mypy src && uv run pytest -q); \
	done

.env:          ## local settings (development accounts); edit to override
	cp .env.example .env
