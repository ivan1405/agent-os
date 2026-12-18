#!/usr/bin/env bash
# Boots infrastructure + registry, seeds it, then starts marketplace late and verifies over HTTP.
#   marketplace/tests/e2e/run.sh          run and tear down
#   KEEP=1 marketplace/tests/e2e/run.sh   leave the stack running
set -euo pipefail
export E2E_DIR="$(cd "$(dirname "$0")" && pwd)"
export E2E_RUN="${E2E_RUN:-$(date +%s)}"
root="$E2E_DIR/../../.."
(cd "$root" && uv run -q infrastructure/scripts/catalog.py) > "$E2E_DIR/catalog.json"
chmod 644 "$E2E_DIR/catalog.json"
compose() { docker compose -f "$E2E_DIR/compose.yaml" "$@"; }
[ -n "${KEEP:-}" ] || trap 'compose --profile "*" down -v --remove-orphans >/dev/null 2>&1' EXIT
compose --profile marketplace build registry marketplace
compose up -d --wait registry identity licensing
compose --profile e2e run --rm acceptance seed
compose --profile marketplace up -d --wait marketplace marketplace-worker
compose --profile e2e run --rm acceptance verify
