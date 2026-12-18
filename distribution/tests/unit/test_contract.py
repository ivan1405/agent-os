"""The reviewed contract and the schema the service generates describe the same operations."""

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

from agentos_distribution.main import create_app
from agentos_distribution.settings import Settings

CONTRACT = Path(__file__).parents[3] / "contracts" / "http" / "distribution" / "v1" / "openapi.yaml"
METHODS = ("get", "post", "patch", "put", "delete")


def _operations(spec: dict[str, Any]) -> dict[tuple[str, str], tuple[str, set[str], bool]]:
    found = {}
    for path, item in spec["paths"].items():
        if path.startswith("/health/"):
            continue
        for method in METHODS:
            if method in item:
                op = item[method]
                success = {code for code in op["responses"] if code.startswith("2")}
                found[(method, re.sub(r"\{[^}]+\}", "{}", path))] = (
                    op["operationId"],
                    success,
                    "requestBody" in op,
                )
    return found


@pytest.fixture
def live(tmp_path: Path) -> dict[str, Any]:
    for name in ("service_secret", "db_password", "broker_password"):
        (tmp_path / name).write_text(f"synthetic-{name}-0123456789")
    settings = Settings.from_env(
        {"AGENTOS_ENV": "development", "AGENTOS_SECRETS_DIR": str(tmp_path)}
    )
    schema: dict[str, Any] = create_app(settings).openapi()
    return schema


def test_live_schema_matches_the_reviewed_contract(live: dict[str, Any]) -> None:
    contract = yaml.safe_load(CONTRACT.read_text(encoding="utf-8"))
    assert _operations(live) == _operations(contract)
    assert _operations(contract)[("post", "/mcp/v1")] == ("callMcp", {"200", "202"}, True)
    assert len(_operations(contract)) == 16
