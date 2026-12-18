"""Usage export (brief section 5) in the `UsagePage` shape every usage source exposes."""

from typing import Any

import pytest

from agentos_runtime.application.ports import ModelCall, ModelResult
from agentos_runtime.domain.pricing import Tokens
from tests.conftest import ADMIN, OTHER_TENANT, TENANT, VIEWER
from tests.fakes import AGENT, definition, reply
from tests.integration.harness import Harness

pytestmark = pytest.mark.integration
RATE_VERSION = "runtime-sim-2026-12-01"
PATH = f"/internal/v1/tenants/{TENANT}/usage"


def expected(run_id: str, sequence: int) -> dict[str, Any]:
    return {
        "usage_id": f"native:{run_id}:step_1",
        "sequence": sequence,
        "source": {
            "kind": "native",
            "run_id": run_id,
            "session_id": None,
            "agent_id": str(AGENT),
            "agent_version": 1,
            "simulated": True,
        },
        "provider": "local",
        "model": "sim-small",
        "invocation_id": None,
        "tokens": {
            "input_uncached": 1000,
            "cache_read": 0,
            "cache_write": 0,
            "output": 250,
            "reasoning": None,
        },
        "missing_categories": [],
        "confirmed": True,
        "pricing": {
            "status": "priced",
            "currency": "USD",
            "rate_version": RATE_VERSION,
            "estimated_cost": "0.004000",
        },
    }


def without_times(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    assert all(i["occurred_at"].endswith("Z") and i["recorded_at"].endswith("Z") for i in items)
    return [{k: v for k, v in i.items() if k not in ("occurred_at", "recorded_at")} for i in items]


async def run_once(h: Harness, question: str) -> str:
    run_id: str = (await h.start(1, {"question": question})).json()["id"]
    await h.drain()
    return run_id


async def page(h: Harness, service: str = "finops", path: str = PATH, **params: Any) -> Any:
    return await h.client.get(path, params=params, headers=h.service(service))


async def test_pages_stay_inside_the_first_boundary_and_continue_incrementally(
    harness: Harness,
) -> None:
    h = harness
    h.registry.publish(TENANT, definition())
    first, second = await run_once(h, "q1"), await run_once(h, "q2")

    one = await page(h, limit=1)
    assert one.status_code == 200
    body = one.json()
    assert without_times(body["items"]) == [expected(first, 1)]
    assert body["snapshot"]["boundary"] == "2"
    assert body["coverage"] == {"complete": True, "sources": []}

    third = await run_once(h, "q3")
    two = (await page(h, limit=1, cursor=body["next_cursor"])).json()
    assert without_times(two["items"]) == [expected(second, 2)]
    assert (two["next_cursor"], two["snapshot"]) == (None, body["snapshot"])

    more = (await page(h, since_boundary="2")).json()
    assert without_times(more["items"]) == [expected(third, 3)]
    assert (more["snapshot"]["boundary"], more["next_cursor"]) == ("3", None)


async def test_cursors_are_bound_to_tenant_and_filters(harness: Harness) -> None:
    h = harness
    h.registry.publish(TENANT, definition())
    await run_once(h, "q1")
    await run_once(h, "q2")
    cursor = (await page(h, limit=1)).json()["next_cursor"]

    tampered = cursor[:-2] + ("AA" if cursor[-2:] != "AA" else "BB")
    for path, params in [
        (f"/internal/v1/tenants/{OTHER_TENANT}/usage", {"cursor": cursor}),
        (PATH, {"cursor": cursor, "since_boundary": "1"}),
        (PATH, {"cursor": cursor, "occurred_from": "2026-01-01T00:00:00Z"}),
        (PATH, {"cursor": tampered}),
    ]:
        response = await page(h, path=path, **params)
        assert (response.status_code, response.json()["error"]["code"]) == (400, "bad_request")


async def test_tenants_only_see_their_own_usage(harness: Harness) -> None:
    h = harness
    h.registry.publish(TENANT, definition())
    await run_once(h, "q1")
    other = (await page(h, path=f"/internal/v1/tenants/{OTHER_TENANT}/usage")).json()
    assert (other["items"], other["snapshot"]["boundary"]) == ([], "0")


async def test_only_admins_and_backfill_services_export(harness: Harness) -> None:
    h = harness
    h.registry.publish(TENANT, definition())
    run_id = await run_once(h, "q1")

    admin = await h.client.get("/api/v1/runtime/usage", headers=h.user(ADMIN, "admin"))
    assert without_times(admin.json()["items"]) == [expected(run_id, 1)]
    viewer = await h.client.get("/api/v1/runtime/usage", headers=h.user(VIEWER, "viewer"))
    assert viewer.status_code == 403
    assert (await page(h, "observability")).status_code == 200
    assert (await page(h, "evaluations")).status_code == 403


async def test_export_rechecks_the_runtime_license(harness: Harness) -> None:
    h = harness
    h.core.entitlements[(str(TENANT), "runtime")] = "expired"
    denied = await page(h)
    assert (denied.status_code, denied.json()["error"]["code"]) == (403, "module_not_licensed")
    h.core.licensing_status = 503
    unavailable = await page(h)
    assert (unavailable.status_code, unavailable.json()["error"]["code"]) == (
        503,
        "dependency_unavailable",
    )


async def test_unreported_categories_stay_null_and_unpriced(harness: Harness) -> None:
    h = harness
    h.registry.publish(TENANT, definition())

    async def partial(call: ModelCall) -> ModelResult:
        return reply(call, tokens=Tokens(input_uncached=1000, cache_read=None, cache_write=None))

    h.gateway.script = [partial]
    run_id = await run_once(h, "q1")

    (record,) = without_times((await page(h)).json()["items"])
    assert record == expected(run_id, 1) | {
        "tokens": {
            "input_uncached": 1000,
            "cache_read": None,
            "cache_write": None,
            "output": 0,
            "reasoning": None,
        },
        "missing_categories": ["cache_read", "cache_write"],
        "confirmed": False,
        "pricing": {"status": "unpriced", "currency": "USD", "rate_version": None,
                    "estimated_cost": None},
    }  # fmt: skip
    (event,) = [e for e in await h.events() if e["type"] == "usage.recorded"]
    assert (event["data"]["tokens"], event["data"]["missing_categories"]) == (
        {"input_uncached": 1000, "cache_read": None, "cache_write": None, "output": 0},
        ["cache_read", "cache_write"],
    )
    run = await h.run(run_id)
    assert run["usage"]["tokens"]["cache_read"] is None
