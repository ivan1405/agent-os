import json
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from uuid import UUID

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from agentos_runtime.adapters import events
from tests.conftest import CONTRACTS, TENANT

AT = datetime(2026, 12, 18, 19, 29, 58, tzinfo=UTC)
RUN = "run_5f0c2d6e9a1b4c7d8e9f0a1b2c3d4e5f"


def validator(name: str) -> Draft202012Validator:
    resources = []
    for path in (CONTRACTS / "events").glob("*/v1/schema.json"):
        schema = json.loads(path.read_text())
        resources.append((schema["$id"], Resource.from_contents(schema)))
    schema = json.loads((CONTRACTS / "events" / name / "v1" / "schema.json").read_text())
    return Draft202012Validator(schema, registry=Registry().with_resources(resources))


def usage_row(**overrides: Any) -> SimpleNamespace:
    values: dict[str, Any] = {
        "tenant_id": TENANT,
        "event_id": UUID("e1000000-0000-4000-8000-000000000001"),
        "usage_id": f"native:{RUN}:step_1",
        "run_id": RUN,
        "agent_id": UUID("7a1b2c3d-0000-4000-8000-00000000000a"),
        "agent_version": 1,
        "simulated": True,
        "occurred_at": AT,
        "recorded_at": AT,
        "provider": "local",
        "model": "sim-small",
        "input_uncached": 1000,
        "cache_read": 0,
        "cache_write": 0,
        "output": 250,
        "reasoning": None,
        "pricing_status": "priced",
        "currency": "USD",
        "rate_version": "runtime-sim-2026-12-01",
        "estimated_cost": Decimal("0.004000000000"),
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_usage_recorded_matches_the_contract() -> None:
    envelope = events.usage_recorded(usage_row(), "corr-1")
    body = json.loads(envelope.encode())
    assert list(validator("usage.recorded").iter_errors(body)) == []
    assert body["id"] == "e1000000-0000-4000-8000-000000000001"
    assert body["producer"] == "runtime"
    assert body["data"] == {
        "usage_id": f"native:{RUN}:step_1",
        "source": {
            "kind": "native",
            "run_id": RUN,
            "session_id": None,
            "agent_id": "7a1b2c3d-0000-4000-8000-00000000000a",
            "agent_version": 1,
            "simulated": True,
        },
        "occurred_at": "2026-12-18T19:29:58Z",
        "provider": "local",
        "model": "sim-small",
        "tokens": {"input_uncached": 1000, "cache_read": 0, "cache_write": 0, "output": 250},
        "missing_categories": [],
        "pricing": {
            "status": "priced",
            "currency": "USD",
            "rate_version": "runtime-sim-2026-12-01",
            "estimated_cost": "0.004000",
        },
    }


def test_unpriced_usage_matches_the_contract() -> None:
    row = usage_row(
        pricing_status="missing_rate", estimated_cost=None, reasoning=12, provider="openai"
    )
    body = json.loads(events.usage_recorded(row, None).encode())
    assert list(validator("usage.recorded").iter_errors(body)) == []
    assert body["data"]["tokens"]["reasoning"] == 12
    assert body["data"]["pricing"]["estimated_cost"] is None


def test_unreported_categories_are_published_as_null() -> None:
    row = usage_row(
        cache_read=None,
        output=None,
        pricing_status="unpriced",
        rate_version=None,
        estimated_cost=None,
    )
    body = json.loads(events.usage_recorded(row, None).encode())
    assert list(validator("usage.recorded").iter_errors(body)) == []
    assert body["data"]["tokens"] == {
        "input_uncached": 1000,
        "cache_read": None,
        "cache_write": 0,
        "output": None,
    }
    assert body["data"]["missing_categories"] == ["cache_read", "output"]
    assert body["data"]["pricing"] == {
        "status": "unpriced",
        "currency": "USD",
        "rate_version": None,
        "estimated_cost": None,
    }


def test_run_completed_matches_the_contract() -> None:
    run = SimpleNamespace(
        id=RUN,
        tenant_id=TENANT,
        agent_id=UUID("7a1b2c3d-0000-4000-8000-00000000000a"),
        agent_version=2,
        status="failed",
        mode="playground",
        started_at=None,
        created_at=AT,
        tool_call_count=0,
        error_code="provider_outcome_unknown",
        correlation_id=None,
    )
    body = json.loads(
        events.run_completed(run, finished_at=AT, usage_ids=[f"native:{RUN}:step_1"]).encode()
    )
    assert list(validator("run.completed").iter_errors(body)) == []
    assert body["data"]["started_at"] == "2026-12-18T19:29:58Z"
    assert body["data"]["agent_version"] == 2


def test_usage_names_the_user_who_started_the_run() -> None:
    initiator = events.run_initiator("a1000000-0000-4000-8000-000000000001")
    body = json.loads(events.usage_recorded(usage_row(), None, initiator).encode())
    assert list(validator("usage.recorded").iter_errors(body)) == []
    assert body["data"]["source"]["initiated_by"] == "a1000000-0000-4000-8000-000000000001"
    assert events.run_initiator("distribution") is None
