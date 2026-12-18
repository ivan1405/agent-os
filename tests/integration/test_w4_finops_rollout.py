"""Workflow 4: license FinOps for one tenant after usage arrived, backfill, reprice, revoke live."""

import uuid
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import pytest

from agentos_tests.compose import ComposeProject
from agentos_tests.gateway import ADA, CORE, MAYA, OPERATOR, Client, error, eventually, expect
from agentos_tests.journeys import (
    backfill,
    cost_lines,
    grant,
    import_sessions,
    licensed,
    model_cost,
    price_model,
    priced_model,
    reprice,
    revoke,
)

pytestmark = [
    pytest.mark.requires_stack,
    pytest.mark.requires_modules(*CORE, "ingestion", "finops"),
    pytest.mark.requires_contracts("identity", "licensing", "ingestion", "finops"),
]
LOCKED = (403, "module_not_licensed")


def sources(backfill: dict[str, Any]) -> dict[str, tuple[object, object]]:
    """Status and inserted count per source. Runtime is not licensed here, so the run as a
    whole is `partial`; ingestion is the source this journey depends on."""
    return {item["source"]: (item["status"], item["inserted"]) for item in backfill["sources"]}


def capability(user: Client, module_id: str) -> dict[str, object]:
    modules = expect(user.get("/api/v1/me/capabilities"), 200)["modules"]
    entry: dict[str, object] = next(m for m in modules if m["id"] == module_id)
    return {key: entry[key] for key in ("available", "licensed", "actions", "reason")}


def test_finops_for_one_tenant_backfills_once_and_revokes_without_redeploy(
    sign_in: Callable[[str], Client], own_stack: ComposeProject
) -> None:
    operator, ada, maya, run = sign_in(OPERATOR), sign_in(ADA), sign_in(MAYA), uuid.uuid4().hex[:8]
    with licensed(operator, "northwind", "ingestion"):
        containers = own_stack.started_at()
        import_sessions(ada, run)
        assert error(ada.call("finops", "get_breakdown", params={"dimension": "model"})) == LOCKED

        license = grant(operator, "northwind", "finops")
        price_model(ada, run)
        assert sources(backfill(ada, "incremental"))["ingestion"][0] == "completed"
        lines = eventually(lambda: cost_lines(ada, run) or None)
        assert len(lines) == 1, "one line for the priced session, live or backfilled"

        # Lines stored before the price existed stay unpriced until an audited repricing.
        repricing = reprice(ada, run)
        assert (repricing["model"], repricing["examined"]) == (priced_model(run), 1)
        assert eventually(lambda: model_cost(ada, run)) == Decimal("0.004")

        full = backfill(ada, "full")
        assert (full["inserted"], sources(full)["ingestion"]) == (0, ("completed", 0))
        assert model_cost(ada, run) == Decimal("0.004"), "a second backfill must not double count"

        assert error(maya.call("finops", "get_breakdown", params={"dimension": "model"})) == LOCKED
        assert capability(maya, "finops") == {
            "available": True,
            "licensed": False,
            "actions": [],
            "reason": "unlicensed",
        }

        revoke(operator, license["id"])
        assert error(ada.call("finops", "get_breakdown", params={"dimension": "model"})) == LOCKED
        assert capability(ada, "finops") == {
            "available": True,
            "licensed": False,
            "actions": [],
            "reason": "unlicensed",
        }
        assert own_stack.started_at() == containers, (
            "licensing changes must not restart any container"
        )
