# Agent OS developer commands. Docker Compose 2.30+ and uv are required.
PROJECTS := $(sort $(dir $(wildcard */pyproject.toml packages/*/pyproject.toml infrastructure/*/pyproject.toml)))

.PHONY: help up down reset ps catalog check-catalog check

help:
	@echo "make up | down | reset | ps | catalog | check-catalog | check"

up:            ## start Core (add PROFILES="finops ingestion" or PROFILES="*")
	docker compose $(foreach p,$(PROFILES),--profile "$(p)") up -d --build --wait

down:
	docker compose --profile "*" down

reset:         ## stop and delete all local data and generated secrets
	docker compose --profile "*" down -v

ps:
	docker compose --profile "*" ps -a

catalog:
	uv run infrastructure/scripts/catalog.py --write

check-catalog:
	uv run infrastructure/scripts/catalog.py --check-catalog

check: check-catalog  ## lint, type-check and test every Python project
	@set -e; for project in $(PROJECTS); do \
		echo "== $$project"; \
		(cd $$project && uv run ruff format --check . && uv run ruff check . && uv run mypy src && uv run pytest -q); \
	done
