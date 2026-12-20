import json
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
import yaml
from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry
from referencing.jsonschema import DRAFT202012

from agentos_marketplace.application.events import CONSUMED_EVENTS, REGISTRY_EVENTS
from agentos_marketplace.config import Settings
from agentos_marketplace.domain.projection import from_registry
from agentos_marketplace.main import create_app
from tests.conftest import ALAN, CONTOSO, GRACE, NORTHWIND
from tests.events import validate_event
from tests.fakes import FakeRegistry, approval_event

ROOT = Path(__file__).resolve().parents[3]
CONTRACT = ROOT / "contracts/http/marketplace/v1/openapi.yaml"
REGISTRY_CONTRACT = ROOT / "contracts/http/registry/v1/openapi.yaml"
METHODS = {"get", "post", "put", "patch", "delete"}


def _operations(path: Path) -> set[tuple[str, str]]:
    document = yaml.safe_load(path.read_text())
    return {
        (method.upper(), route)
        for route, item in document["paths"].items()
        for method in item
        if method in METHODS
    }


def _registry_schema(name: str) -> Draft202012Validator:
    document = yaml.safe_load(REGISTRY_CONTRACT.read_text())
    uri = "urn:agentos:registry-openapi"
    registry: Registry[Any] = Registry().with_resource(uri, DRAFT202012.create_resource(document))
    return Draft202012Validator(
        {"$ref": f"{uri}#/components/schemas/{name}"},
        registry=registry,
        format_checker=FormatChecker(),
    )


def test_app_serves_exactly_the_contract_operations(tmp_path: Path) -> None:
    (tmp_path / "service_secret").write_text("unit-test-service-secret")
    app = create_app(
        Settings(
            secrets_dir=tmp_path,
            database_url_override="postgresql+psycopg://marketplace:unused@127.0.0.1:1/marketplace",
        )
    )
    served = {
        (method.upper(), path) for path, item in app.openapi()["paths"].items() for method in item
    }
    assert served == _operations(CONTRACT)
    assert len(served) == 11


def test_manifest_consumes_the_events_the_worker_subscribes_to() -> None:
    manifest = yaml.safe_load((ROOT / "marketplace/module.yaml").read_text())
    assert manifest["events"]["consumes"] == list(CONSUMED_EVENTS)
    assert manifest["events"]["publishes"] == []
    assert (manifest["profile"], manifest["entitlement"]) == ("marketplace", "marketplace")


@pytest.fixture
def fake() -> FakeRegistry:
    registry = FakeRegistry()
    agent = registry.register(NORTHWIND, GRACE, "Supplier Lookup", capabilities=["Lookup"])
    registry.publish(agent["id"])
    registry.publish(agent["id"])
    registry.withdraw(agent["id"], 1)
    registry.grant(agent["id"], ALAN, "use")
    return registry


def test_fake_registry_documents_match_the_registry_contract(fake: FakeRegistry) -> None:
    agent = next(iter(fake.agents.values()))
    _registry_schema("InternalAgent").validate(agent)
    for body in (
        {
            "action": "launch",
            "version": None,
            "principal": {"user_id": str(ALAN), "role": "viewer"},
        },
        {"action": "launch", "version": 1, "principal": {"user_id": str(ALAN), "role": "viewer"}},
        {
            "action": "manage",
            "version": None,
            "principal": {"user_id": str(ALAN), "role": "viewer"},
        },
    ):
        decision = fake.decide({**body, "tenant_id": str(NORTHWIND), "agent_id": agent["id"]})
        _registry_schema("AccessDecision").validate(decision)
    foreign = fake.decide(
        {
            "tenant_id": str(CONTOSO),
            "agent_id": agent["id"],
            "action": "view",
            "principal": {"user_id": str(ALAN), "role": "admin"},
        }
    )
    assert (foreign["decision"], foreign["reason"], foreign["kind"]) == ("deny", "not_found", None)


def test_fake_registry_events_match_the_event_schemas(fake: FakeRegistry) -> None:
    agent_id = next(iter(fake.agents))
    events = [
        fake.event("agent.registered.v1", agent_id),
        fake.event("agent.updated.v1", agent_id, changes=["grants"]),
        fake.event("agent.version.published.v1", agent_id, version=2),
        fake.event("agent.version.withdrawn.v1", agent_id, version=1),
    ]
    for event in events:
        validate_event(json.loads(event.encode()))
    assert {event.ref for event in events} == set(REGISTRY_EVENTS)


def test_approval_events_used_in_tests_match_the_governance_schema() -> None:
    agent_id = "0b1d5a4e-7c2f-4e8a-9d36-5f4e3c2b1a09"
    events = [
        approval_event(NORTHWIND, agent_id, 2, digest="sha256:" + "a" * 64),
        approval_event(NORTHWIND, agent_id, 1, digest=None, decision="approved", action=None),
    ]
    for event in events:
        validate_event(json.loads(event.encode()))
    assert "action" not in events[1].data


def test_projection_keeps_only_public_registry_fields(fake: FakeRegistry) -> None:
    document = next(iter(fake.agents.values()))
    projection = from_registry({**document, "unexpected": "ignored"})
    assert projection.tenant_id == NORTHWIND and projection.owner_id == GRACE
    assert projection.latest_version == 2 and projection.revision == 5
    assert projection.grants == [{"user_id": str(ALAN), "permission": "use"}]
    assert [(v["version"], v["status"]) for v in projection.versions] == [
        (2, "published"),
        (1, "withdrawn"),
    ]
    assert set(projection.versions[0]) == {
        "version",
        "status",
        "digest",
        "source",
        "published_at",
        "withdrawn_at",
        "model",
        "tools",
        "capabilities",
    }
    assert isinstance(projection.agent_id, UUID)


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
