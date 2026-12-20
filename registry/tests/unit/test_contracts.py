import json
from pathlib import Path

import pytest
import yaml
from jsonschema import ValidationError

from agentos_registry.config import Settings
from agentos_registry.main import create_app
from tests.events import EVENTS, validate_event

REGISTRY = Path(__file__).resolve().parents[2]
CONTRACT = REGISTRY.parent / "contracts" / "http" / "registry" / "v1" / "openapi.yaml"
OWNED_EVENTS = [
    "agent.registered",
    "agent.updated",
    "agent.version.published",
    "agent.version.withdrawn",
]


def _contract_operations() -> set[tuple[str, str]]:
    spec = yaml.safe_load(CONTRACT.read_text())
    return {
        (method.upper(), path)
        for path, item in spec["paths"].items()
        for method in item
        if method in {"get", "post", "put", "patch", "delete"}
    }


def test_app_serves_exactly_the_contract_operations(tmp_path: Path) -> None:
    (tmp_path / "service_secret").write_text("unit-test-service-secret")
    settings = Settings(
        secrets_dir=tmp_path,
        database_url_override="postgresql+psycopg://registry:unused@127.0.0.1:1/registry",
    )
    app = create_app(settings)
    served = {
        (method.upper(), path) for path, item in app.openapi()["paths"].items() for method in item
    }
    assert served == _contract_operations()
    assert len(served) == 23
    assert app.openapi()["paths"]["/api/v1/registry/agents/cloud"]["post"]["operationId"] == (
        "registerCloudAgent"
    )


@pytest.mark.parametrize("event", OWNED_EVENTS)
def test_owned_event_examples_match_their_schema(event: str) -> None:
    for example in (EVENTS / event / "v1" / "examples").glob("*.json"):
        validate_event(json.loads(example.read_text()))


def test_withdrawn_event_schema_rejects_free_text_reason() -> None:
    example = json.loads(
        (EVENTS / "agent.version.withdrawn" / "v1" / "examples" / "basic.json").read_text()
    )
    example["data"]["reason"] = "contains customer data"
    with pytest.raises(ValidationError):
        validate_event(example)


def test_manifest_lists_owned_events() -> None:
    manifest = yaml.safe_load((REGISTRY / "module.yaml").read_text())
    assert manifest["events"]["publishes"] == [f"{name}.v1" for name in OWNED_EVENTS]
    assert manifest["kind"] == "core" and manifest["profile"] is None


def _stray_keys(node: object, path: str = "") -> list[str]:
    if isinstance(node, dict):
        found = [
            f"{path}/{key}" for key, value in node.items() if value is None and " " in str(key)
        ]
        return found + [
            s for key, value in node.items() for s in _stray_keys(value, f"{path}/{key}")
        ]
    if isinstance(node, list):
        return [
            s for index, value in enumerate(node) for s in _stray_keys(value, f"{path}/{index}")
        ]
    return []


def test_contract_has_no_keys_split_from_unquoted_yaml_text() -> None:
    assert _stray_keys(yaml.safe_load(CONTRACT.read_text())) == []
