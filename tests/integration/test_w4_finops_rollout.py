"""Workflow 4: license FinOps for one tenant after usage arrived, backfill once, revoke live."""

import uuid
from collections.abc import Callable

import pytest

from agentos_tests.compose import ComposeProject
from agentos_tests.gateway import ADA, CORE, MAYA, OPERATOR, Client, error, eventually, expect
from agentos_tests.journeys import grant, import_sessions, model_cost, price_model, revoke

pytestmark = [
    pytest.mark.requires_stack,
    pytest.mark.requires_modules(*CORE, "ingestion", "finops"),
    pytest.mark.requires_contracts("identity", "licensing", "ingestion", "finops"),
]
LOCKED = (403, "module_not_licensed")


def capability(user: Client, module_id: str) -> dict[str, object]:
    modules = expect(user.get("/api/v1/me/capabilities"), 200)["modules"]
    entry: dict[str, object] = next(m for m in modules if m["id"] == module_id)
    return {key: entry[key] for key in ("available", "licensed", "actions")}


def test_finops_for_one_tenant_backfills_once_and_revokes_without_redeploy(
    sign_in: Callable[[str], Client], own_stack: ComposeProject
) -> None:
    operator, ada, maya, run = sign_in(OPERATOR), sign_in(ADA), sign_in(MAYA), uuid.uuid4().hex[:8]
    containers = own_stack.started_at()
    import_sessions(ada, run)
    assert error(ada.call("finops", "getCostBreakdown", params={"group_by": "model"})) == LOCKED

    license = grant(operator, "northwind", "finops")
    price_model(ada, run)
    expect(ada.call("finops", "startBackfill", json={"from": "2026-12-01T00:00:00Z"}), 202)
    assert eventually(lambda: model_cost(ada, run)) == "0.004"
    expect(ada.call("finops", "startBackfill", json={"from": "2026-12-01T00:00:00Z"}), 202)
    assert eventually(lambda: model_cost(ada, run)) == "0.004", (
        "a second backfill must not double count"
    )

    assert error(maya.call("finops", "getCostBreakdown", params={"group_by": "model"})) == LOCKED
    assert capability(maya, "finops") == {"available": True, "licensed": False, "actions": []}

    revoke(operator, license["id"])
    assert error(ada.call("finops", "getCostBreakdown", params={"group_by": "model"})) == LOCKED
    assert capability(ada, "finops") == {"available": True, "licensed": False, "actions": []}
    assert own_stack.started_at() == containers, "licensing changes must not restart any container"
