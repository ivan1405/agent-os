# Agent OS developer commands. Docker Compose 2.30+ and uv are required.
-include .env
ifeq ($(AGENTOS_ENV),development)
# Like agentsview, connect the session folders of the coding tools you use, read-only. A folder
# set in .env or the shell wins; AGENTOS_LOCAL_SESSIONS=off connects none.
ifneq ($(AGENTOS_LOCAL_SESSIONS),off)
AGENTOS_CLAUDE_PROJECTS ?= $(wildcard $(HOME)/.claude/projects)
AGENTOS_CODEX_SESSIONS ?= $(wildcard $(HOME)/.codex/sessions)
AGENTOS_COPILOT_SESSIONS ?= $(wildcard $(HOME)/.copilot/session-state)
endif
# Your own sign-in, from git unless .env sets it.
AGENTOS_DEV_USER_EMAIL ?= $(shell git config user.email 2>/dev/null)
AGENTOS_DEV_USER_NAME ?= $(shell git config user.name 2>/dev/null)
export AGENTOS_CLAUDE_PROJECTS AGENTOS_CODEX_SESSIONS AGENTOS_COPILOT_SESSIONS
export AGENTOS_DEV_USER_EMAIL AGENTOS_DEV_USER_NAME
endif
# Real session folders add their read-only ingestion overlay.
SOURCE_OVERLAYS := $(if $(AGENTOS_CLAUDE_PROJECTS),ingestion/sources/claude-code.yaml) \
	$(if $(AGENTOS_CODEX_SESSIONS),ingestion/sources/codex.yaml) \
	$(if $(AGENTOS_COPILOT_SESSIONS),ingestion/sources/copilot.yaml)
COMPOSE := docker compose $(if $(strip $(SOURCE_OVERLAYS)),-f compose.yaml $(addprefix -f ,$(SOURCE_OVERLAYS)))
PROJECTS := $(sort $(dir $(wildcard */pyproject.toml packages/*/pyproject.toml infrastructure/*/pyproject.toml)))

.PHONY: help up down reset ps catalog check-catalog check

help:
	@echo "make up | down | reset | ps | catalog | check-catalog | check"

up: .env      ## start Core (add PROFILES="finops ingestion" or PROFILES="*")
	@echo "Session folders (read-only): $(or $(strip $(AGENTOS_CLAUDE_PROJECTS) $(AGENTOS_CODEX_SESSIONS) $(AGENTOS_COPILOT_SESSIONS)),none found)"
	$(COMPOSE) $(foreach p,$(PROFILES),--profile "$(p)") up -d --build --wait
	@$(if $(AGENTOS_DEV_USER_EMAIL),echo "Sign in as $(AGENTOS_DEV_USER_EMAIL) with password agentos-dev",echo "No sign-in created: set AGENTOS_DEV_USER_EMAIL in .env")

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
