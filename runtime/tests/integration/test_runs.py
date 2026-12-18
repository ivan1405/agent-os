import asyncio
import json
from datetime import timedelta
from typing import Any

import pytest

from agentos_runtime.adapters.store import RunStore
from agentos_runtime.application.ports import (
    Actor,
    ModelCall,
    ModelFailure,
    ModelResult,
    ToolCall,
)
from agentos_runtime.application.runs import utcnow
from agentos_runtime.domain.runs import ErrorCode
from tests.conftest import ADMIN, OTHER_TENANT, TENANT, VIEWER
from tests.fakes import AGENT, definition, digest_of, reply
from tests.integration.harness import Harness, wait_for

pytestmark = pytest.mark.integration
V1 = definition("Answer in one sentence.", model="sim-small")
V2 = definition("Answer in detail with prices.", model="sim-large")


async def test_version_integrity_acceptance(harness: Harness) -> None:
    h = harness
    assert h.registry.publish(TENANT, V1) == 1
    assert h.registry.publish(TENANT, V2) == 2

    first = await h.start(1)
    assert first.status_code == 202, first.text
    run_id = first.json()["id"]
    assert first.headers["location"] == f"/api/v1/runtime/runs/{run_id}"
    assert first.json()["status"] == "queued"
    assert await h.drain() == 1

    run = await h.run(run_id)
    assert run["status"] == "succeeded"
    assert run["agent_version"] == 1
    assert run["output"] == {"text": "[sim-small] Answer in one sentence."}
    assert run["execution"] == {
        "digest": digest_of(V1),
        "provider": "local",
        "model": "sim-small",
        "simulated": True,
        "rate_version": "runtime-sim-2026-12-01",
    }
    assert run["usage"] == {
        "tokens": {"input_uncached": 1000, "cache_read": 0, "cache_write": 0, "output": 250},
        "pricing_status": "priced",
        "currency": "USD",
        "estimated_cost": "0.004000",
        "usage_ids": [f"native:{run_id}:step_1"],
    }
    assert h.gateway.calls[0].instructions == "Answer in one sentence."
    assert h.gateway.calls[0].model == "sim-small"

    second = await h.start(2)
    await h.drain()
    run2 = await h.run(second.json()["id"])
    assert run2["output"] == {"text": "[sim-large] Answer in detail with prices."}
    assert run2["usage"]["estimated_cost"] == "0.008000"

    h.registry.withdraw(TENANT, 1)
    denied = await h.start(1)
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "forbidden"
    assert denied.json()["error"]["details"] == [
        {"field": "agent_version", "issue": "version_withdrawn"}
    ]
    assert len(h.gateway.calls) == 2
    assert (await h.start(2)).status_code == 202
    # The finished v1 run keeps its v1 provenance after withdrawal.
    assert (await h.run(run_id))["execution"]["digest"] == digest_of(V1)


async def test_repeated_idempotency_key_makes_one_provider_request(harness: Harness) -> None:
    h = harness
    h.registry.publish(TENANT, V1)
    headers = h.user(**{"Idempotency-Key": "retry-7"})
    responses = await asyncio.gather(*(h.start(1, headers=headers) for _ in range(5)))
    assert sorted(r.status_code for r in responses) == [200, 200, 200, 200, 202]
    assert len({r.json()["id"] for r in responses}) == 1
    await h.drain()
    again = await h.start(1, headers=headers)
    assert (again.status_code, again.json()["status"]) == (200, "succeeded")
    assert await h.drain() == 0
    assert len(h.gateway.calls) == 1

    conflict = await h.start(1, {"question": "Something else?"}, headers=headers)
    assert (conflict.status_code, conflict.json()["error"]["code"]) == (409, "conflict")
    other_user = await h.start(
        1, headers=h.user(sub=ADMIN, role="admin", **{"Idempotency-Key": "retry-7"})
    )
    assert other_user.status_code == 202


@pytest.mark.parametrize("version", ["latest", "1", 0, None, 1.5])
async def test_execution_requires_an_exact_version(harness: Harness, version: object) -> None:
    harness.registry.publish(TENANT, V1)
    response = await harness.client.post(
        "/api/v1/runtime/runs",
        json={"agent_id": str(AGENT), "agent_version": version, "input": {"question": "x"}},
        headers=harness.user(),
    )
    assert (response.status_code, response.json()["error"]["code"]) == (422, "validation_failed")
    assert harness.registry.calls == 0


async def test_input_is_validated_against_the_version_schema(harness: Harness) -> None:
    harness.registry.publish(TENANT, V1)
    response = await harness.start(1, {"question": 5, "extra": True})
    assert response.status_code == 422
    assert response.json()["error"]["details"] == [
        {"field": "input", "issue": "additionalProperties"},
        {"field": "input.question", "issue": "type"},
    ]


async def test_tenant_isolation_and_viewer_scope(harness: Harness) -> None:
    h = harness
    h.registry.publish(TENANT, V1)
    run_id = (await h.start(1)).json()["id"]
    outsider = h.user(sub=ADMIN, role="admin", tenant=OTHER_TENANT)
    viewer = h.user(sub=VIEWER, role="viewer")
    for headers in (outsider, viewer):
        response = await h.client.get(f"/api/v1/runtime/runs/{run_id}", headers=headers)
        assert (response.status_code, response.json()["error"]["code"]) == (404, "not_found")
        cancel = await h.client.post(f"/api/v1/runtime/runs/{run_id}/cancel", headers=headers)
        assert cancel.status_code == 404
    assert (await h.start(1, headers=outsider)).status_code == 404
    mine = (await h.start(1, headers=viewer)).json()["id"]
    listed = await h.client.get("/api/v1/runtime/runs", headers=viewer)
    assert [item["id"] for item in listed.json()["items"]] == [mine]
    everyone = await h.client.get("/api/v1/runtime/runs", headers=h.user(sub=ADMIN, role="admin"))
    assert [item["id"] for item in everyone.json()["items"]] == [mine, run_id]
    bad_id = await h.client.get("/api/v1/runtime/runs/run_x", headers=h.user())
    assert bad_id.status_code == 404


async def test_list_pagination_cursor_is_tenant_bound(harness: Harness) -> None:
    h = harness
    h.registry.publish(TENANT, V1)
    ids = [(await h.start(1)).json()["id"] for _ in range(3)]
    page = (await h.client.get("/api/v1/runtime/runs?limit=2", headers=h.user())).json()
    assert [item["id"] for item in page["items"]] == ids[::-1][:2]
    assert "input" not in page["items"][0]
    rest = await h.client.get(
        "/api/v1/runtime/runs", params={"limit": 2, "cursor": page["next_cursor"]}, headers=h.user()
    )
    assert ([item["id"] for item in rest.json()["items"]], rest.json()["next_cursor"]) == (
        ids[:1],
        None,
    )
    stolen = await h.client.get(
        "/api/v1/runtime/runs",
        params={"cursor": page["next_cursor"]},
        headers=h.user(sub=ADMIN, role="admin", tenant=OTHER_TENANT),
    )
    assert (stolen.status_code, stolen.json()["error"]["code"]) == (400, "bad_request")


async def test_approval_is_required_for_the_exact_version(harness: Harness) -> None:
    h = harness
    for tenant in (TENANT, OTHER_TENANT):
        h.registry.publish(tenant, V1)
    assert (await h.start(1)).status_code == 202
    assert h.governance.calls == []

    h.requirements.require(TENANT, "agent.execute")
    missing = await h.start(1)
    assert missing.status_code == 403
    assert missing.json()["error"]["details"] == [
        {"field": "agent_version", "issue": "approval_required"},
        {"field": "approval", "issue": "approval_missing"},
    ]
    h.governance.approve(TENANT, 1, digest_of(V2))
    assert (await h.start(1)).json()["error"]["details"][1] == {
        "field": "approval",
        "issue": "digest_mismatch",
    }
    h.governance.available = False
    down = await h.start(1)
    assert (down.status_code, down.json()["error"]["details"]) == (
        503,
        [{"field": "dependency", "issue": "governance"}],
    )
    outsider = h.user(sub=ADMIN, role="admin", tenant=OTHER_TENANT)
    assert (await h.start(1, headers=outsider)).status_code == 202
    h.governance.available = True
    h.requirements.available = False
    for headers in (h.user(), outsider):
        unknown = await h.start(1, headers=headers)
        assert unknown.json()["error"]["details"] == [{"field": "dependency", "issue": "identity"}]
    h.requirements.available = True

    h.governance.approve(TENANT, 1, digest_of(V1))
    approved = (await h.start(1)).json()["id"]
    assert h.governance.calls[-1] == (TENANT, AGENT, 1, "agent.execute", digest_of(V1))
    await h.drain()
    assert (await h.run(approved))["status"] == "succeeded"


async def test_approval_revoked_before_start_fails_the_run(harness: Harness) -> None:
    h = harness
    h.registry.publish(TENANT, V1)
    h.requirements.require(TENANT, "agent.execute")
    h.governance.approve(TENANT, 1, digest_of(V1))
    run_id = (await h.start(1)).json()["id"]
    h.governance.approved.clear()
    await h.drain()
    run = await h.run(run_id)
    assert (run["status"], run["error"]["code"]) == ("failed", "access_denied")
    assert h.gateway.calls == []


async def test_dependencies_fail_closed(harness: Harness) -> None:
    h = harness
    h.registry.publish(TENANT, V1)
    h.registry.available = False
    down = await h.start(1)
    assert down.status_code == 503
    assert down.json()["error"]["details"] == [{"field": "dependency", "issue": "registry"}]
    h.registry.available = True
    h.core.entitlements[(str(TENANT), "runtime")] = "suspended"
    assert (await h.start(1)).json()["error"]["code"] == "module_not_licensed"
    h.core.licensing_status = 503
    assert (await h.start(1)).status_code == 503
    assert len(h.gateway.calls) == 0


async def test_withdrawal_after_queueing_is_enforced_at_start(harness: Harness) -> None:
    h = harness
    h.registry.publish(TENANT, V1)
    run_id = (await h.start(1)).json()["id"]
    h.registry.withdraw(TENANT, 1)
    await h.drain()
    run = await h.run(run_id)
    assert (run["status"], run["error"]["code"]) == ("failed", "access_denied")
    assert h.gateway.calls == []


async def test_license_is_rechecked_by_the_worker(harness: Harness) -> None:
    h = harness
    h.registry.publish(TENANT, V1)
    revoked = (await h.start(1)).json()["id"]
    h.core.entitlements[(str(TENANT), "runtime")] = "revoked"
    await h.drain()
    del h.core.entitlements[(str(TENANT), "runtime")]
    run = await h.run(revoked)
    assert (run["status"], run["error"]) == (
        "failed",
        {
            "code": "license_revoked",
            "message": "This workspace no longer has an active runtime license.",
            "retryable": False,
        },
    )
    down = (await h.start(1)).json()["id"]
    h.core.licensing_status = 503
    await h.drain()
    h.core.licensing_status = 200
    assert (await h.run(down))["error"]["code"] == "dependency_unavailable"
    assert h.gateway.calls == []


async def test_built_in_tool_runs_over_seeded_data(harness: Harness) -> None:
    h = harness
    h.registry.publish(TENANT, definition(tools=["catalog.search"]))

    async def ask_tool(call: ModelCall) -> ModelResult:
        return reply(
            call, None, stop_reason="tool_use",
            tool_calls=[ToolCall("call_1", "catalog_search", {"query": "hardware", "limit": 2})],
        )  # fmt: skip

    async def answer(call: ModelCall) -> ModelResult:
        return reply(call, "Two hardware products are listed.")

    h.gateway.script = [ask_tool, answer]
    run_id = (await h.start(1)).json()["id"]
    await h.drain()
    run = await h.run(run_id)
    assert (run["status"], run["output"], run["tool_call_count"]) == (
        "succeeded",
        {"text": "Two hardware products are listed."},
        1,
    )
    assert [(s["seq"], s["kind"], s["status"], s["tool_id"]) for s in run["steps"]] == [
        (1, "model", "completed", None),
        (2, "tool", "completed", "catalog.search"),
        (3, "model", "completed", None),
    ]
    assert run["usage"]["usage_ids"] == [f"native:{run_id}:step_1", f"native:{run_id}:step_3"]
    assert run["usage"]["estimated_cost"] == "0.008000"
    assert [tool["name"] for tool in h.gateway.calls[0].tools] == ["catalog_search"]
    tool_message = h.gateway.calls[1].messages[-1]
    assert (tool_message["role"], tool_message["tool_call_id"]) == ("tool", "call_1")
    assert [item["id"] for item in json.loads(tool_message["text"])["items"]] == ["P-100", "P-110"]


async def test_unapproved_tool_is_never_executed(harness: Harness) -> None:
    h = harness
    h.registry.publish(TENANT, definition(tools=[]))

    async def ask_tool(call: ModelCall) -> ModelResult:
        return reply(call, None, tool_calls=[ToolCall("c1", "catalog_search", {"query": "x"})])

    h.gateway.script = [ask_tool]
    run_id = (await h.start(1)).json()["id"]
    await h.drain()
    run = await h.run(run_id)
    assert (run["status"], run["error"]["code"], run["tool_call_count"]) == (
        "failed",
        "tool_not_permitted",
        0,
    )
    assert [(s["kind"], s["status"]) for s in run["steps"]] == [
        ("model", "completed"),
        ("tool", "failed"),
    ]


@pytest.mark.parametrize(
    ("failure", "code", "retryable", "step"),
    [
        (ModelFailure(ErrorCode.PROVIDER_UNAVAILABLE, processed=False, retryable=True), "provider_unavailable", True, "failed"),
        (ModelFailure(ErrorCode.PROVIDER_OUTCOME_UNKNOWN, processed=None, retryable=True), "provider_outcome_unknown", False, "unknown"),
    ],
)  # fmt: skip
async def test_provider_failures_are_never_retried(
    harness: Harness, failure: ModelFailure, code: str, retryable: bool, step: str
) -> None:
    h = harness
    h.registry.publish(TENANT, V1)

    async def fail(call: ModelCall) -> ModelResult:
        raise failure

    h.gateway.script = [fail]
    run_id = (await h.start(1)).json()["id"]
    await h.drain()
    await h.drain()
    run = await h.run(run_id)
    assert (run["status"], run["error"]["code"], run["error"]["retryable"]) == (
        "failed",
        code,
        retryable,
    )
    assert [s["status"] for s in run["steps"]] == [step]
    assert run["usage"]["usage_ids"] == []
    assert len(h.gateway.calls) == 1


async def test_crash_after_dispatch_is_resolved_unknown_without_resending(harness: Harness) -> None:
    h = harness
    h.registry.publish(TENANT, V1)
    run_id = (await h.start(1)).json()["id"]
    store = RunStore(h.engine)
    claimed = await store.claim("crashed-worker", utcnow())
    assert claimed is not None and claimed.id == run_id
    await store.dispatch_model_step(claimed, "crashed-worker", 1, utcnow())
    await h.sql("UPDATE runs SET lease_expires_at = now() - interval '1 second'")
    assert await h.drain() == 1
    run = await h.run(run_id)
    assert (run["status"], run["error"]["code"], run["error"]["retryable"]) == (
        "failed",
        "provider_outcome_unknown",
        False,
    )
    assert [s["status"] for s in run["steps"]] == ["unknown"]
    assert h.gateway.calls == []


async def test_a_claimed_run_is_not_claimed_twice(harness: Harness) -> None:
    h = harness
    h.registry.publish(TENANT, V1)
    await h.start(1)
    store = RunStore(h.engine)
    first, second = await asyncio.gather(store.claim("a", utcnow()), store.claim("b", utcnow()))
    assert [row is not None for row in (first, second)].count(True) == 1


async def test_cancel_queued_and_running_runs(harness: Harness) -> None:
    h = harness
    h.registry.publish(TENANT, V1)
    queued = (await h.start(1)).json()["id"]
    response = await h.client.post(f"/api/v1/runtime/runs/{queued}/cancel", headers=h.user())
    assert response.status_code == 202
    assert (response.json()["status"], response.json()["error"]["code"]) == (
        "cancelled",
        "cancelled",
    )

    running = (await h.start(1)).json()["id"]
    h.gateway.gate = asyncio.Event()
    worker = asyncio.create_task(h.executor.run_once())
    await wait_for(lambda: len(h.gateway.calls) == 1)
    response = await h.client.post(f"/api/v1/runtime/runs/{running}/cancel", headers=h.user())
    assert (response.json()["status"], response.json()["cancel_requested"]) == ("running", True)
    await asyncio.wait_for(worker, 5)
    run = await h.run(running)
    assert (run["status"], [s["status"] for s in run["steps"]]) == ("cancelled", ["unknown"])
    again = await h.client.post(f"/api/v1/runtime/runs/{running}/cancel", headers=h.user())
    assert again.json()["finished_at"] == run["finished_at"]
    completed = [e for e in await h.events() if e["type"] == "run.completed"]
    assert [(e["data"]["run_id"], e["data"]["status"]) for e in completed] == [
        (queued, "cancelled"),
        (running, "cancelled"),
    ]


async def test_timeouts(harness: Harness) -> None:
    h = harness
    h.registry.publish(TENANT, definition(timeout_ms=1_000))

    async def hang(call: ModelCall) -> ModelResult:
        await asyncio.sleep(call.timeout_ms / 1000)
        raise ModelFailure(ErrorCode.PROVIDER_OUTCOME_UNKNOWN, processed=None, retryable=False)

    h.gateway.script = [hang]
    slow = (await h.start(1)).json()["id"]
    await h.drain()
    run = await h.run(slow)
    assert (run["status"], run["error"]["code"], run["steps"][0]["status"]) == (
        "timed_out",
        "timed_out",
        "unknown",
    )
    stale = (await h.start(1)).json()["id"]
    late = h.make_executor("late-worker", shift=timedelta(minutes=5))
    assert await late.run_once()
    assert (await h.run(stale))["status"] == "timed_out"
    assert len(h.gateway.calls) == 1


async def test_sse_reports_status_until_terminal(harness: Harness) -> None:
    h = harness
    h.registry.publish(TENANT, V1)
    run_id = (await h.start(1)).json()["id"]
    stream = asyncio.create_task(
        h.client.get(f"/api/v1/runtime/runs/{run_id}/events", headers=h.user())
    )
    await asyncio.sleep(0.1)
    await h.drain()
    response = await asyncio.wait_for(stream, 5)
    assert response.headers["content-type"].startswith("text/event-stream")
    events = [
        (block.split("\n")[0].removeprefix("event: "), json.loads(block.split("\n")[1][6:]))
        for block in response.text.strip().split("\n\n")
    ]
    assert events[0][0] == "status" and events[0][1]["status"] == "queued"
    assert [(name, body["status"]) for name, body in events[-2:]] == [
        ("status", "succeeded"),
        ("end", "succeeded"),
    ]
    assert all(set(body) == {"run_id", "status", "updated_at", "error_code"} for _, body in events)
    hidden = await h.client.get(
        f"/api/v1/runtime/runs/{run_id}/events", headers=h.user(sub=VIEWER, role="viewer")
    )
    assert hidden.status_code == 404


async def test_outbox_carries_contract_events_in_the_same_transaction(harness: Harness) -> None:
    from tests.unit.test_events import validator

    h = harness
    h.registry.publish(TENANT, V1)
    run_id = (await h.start(1)).json()["id"]
    await h.drain()
    usage, completed = await h.events()
    assert list(validator("usage.recorded").iter_errors(usage)) == []
    assert list(validator("run.completed").iter_errors(completed)) == []
    assert usage["data"]["usage_id"] == f"native:{run_id}:step_1"
    assert usage["data"]["pricing"]["estimated_cost"] == "0.004000"
    assert completed["data"]["usage_ids"] == [f"native:{run_id}:step_1"]
    assert (completed["data"]["status"], completed["data"]["mode"]) == ("succeeded", "api")
    serialized = json.dumps([usage, completed])
    assert "Which hardware" not in serialized and "Answer in one sentence" not in serialized


async def test_internal_runs_for_services(harness: Harness) -> None:
    h = harness
    h.registry.publish(TENANT, V1)
    body = {
        "tenant_id": str(TENANT),
        "on_behalf_of": {"user_id": VIEWER, "role": "viewer"},
        "agent_id": str(AGENT),
        "agent_version": 1,
        "input": {"question": "Which hardware is in stock?"},
    }
    created = await h.client.post(
        "/internal/v1/runs",
        json=body,
        headers=h.service("distribution", **{"Idempotency-Key": "mcp-1"}),
    )
    assert created.status_code == 202, created.text
    run = created.json()
    assert (run["mode"], run["created_by"]) == ("mcp", VIEWER)
    replay = await h.client.post(
        "/internal/v1/runs",
        json=body,
        headers=h.service("distribution", **{"Idempotency-Key": "mcp-1"}),
    )
    assert (replay.status_code, replay.json()["id"]) == (200, run["id"])
    path = f"/internal/v1/runs/{run['id']}?tenant_id={TENANT}"
    assert (await h.client.get(path, headers=h.service("distribution"))).status_code == 200
    assert (await h.client.get(path, headers=h.service("evaluations"))).status_code == 404
    wrong_tenant = f"/internal/v1/runs/{run['id']}?tenant_id={OTHER_TENANT}"
    assert (await h.client.get(wrong_tenant, headers=h.service("distribution"))).status_code == 404
    no_key = await h.client.post("/internal/v1/runs", json=body, headers=h.service("evaluations"))
    assert no_key.status_code == 422
    for headers in (
        h.service("studio", **{"Idempotency-Key": "k"}),
        h.user(**{"Idempotency-Key": "k"}),
    ):
        assert (
            await h.client.post("/internal/v1/runs", json=body, headers=headers)
        ).status_code == 403
    viewer_list = await h.client.get(
        "/api/v1/runtime/runs", headers=h.user(sub=VIEWER, role="viewer")
    )
    assert [item["mode"] for item in viewer_list.json()["items"]] == ["mcp"]


async def test_tool_catalog_endpoint(harness: Harness) -> None:
    response = await harness.client.get(
        "/api/v1/runtime/tools", headers=harness.user(sub=VIEWER, role="viewer")
    )
    (tool,) = response.json()["items"]
    assert (tool["id"], tool["timeout_ms"], tool["max_results"], tool["data"]) == (
        "catalog.search",
        2000,
        5,
        "synthetic_seed",
    )
    assert (await harness.client.get("/api/v1/runtime/tools")).status_code == 401


def _execution(version: int = 1, **overrides: object) -> dict[str, object]:
    return {
        "tenant_id": str(TENANT),
        "agent_id": str(AGENT),
        "agent_version": version,
        "input": {"question": "Which hardware is in stock?"},
        "purpose": "evaluation",
        **overrides,
    }


async def _execute(h: Harness, body: dict[str, object], service: str = "evaluations") -> Any:
    call = asyncio.create_task(
        h.client.post("/internal/v1/executions", json=body, headers=h.service(service))
    )
    while not call.done():
        await h.drain()
        await asyncio.sleep(0.01)
    return call.result()


async def test_evaluation_executions_return_output_and_record_usage(harness: Harness) -> None:
    h = harness
    h.registry.publish(TENANT, V1)
    response = await _execute(h, _execution())
    assert response.status_code == 200, response.text
    result = response.json()
    run_id = result["id"]
    assert result["output"] == "[sim-small] Answer in one sentence."
    assert (result["status"], result["mode"], result["created_by"], result["agent_version"]) == (
        "succeeded",
        "evaluation",
        "service:evaluations",
        1,
    )
    assert result["usage"]["estimated_cost"] == "0.004000"
    usage, completed = await h.events()
    assert (usage["type"], usage["data"]["usage_id"]) == (
        "usage.recorded",
        f"native:{run_id}:step_1",
    )
    assert (completed["data"]["mode"], completed["data"]["agent_version"]) == ("evaluation", 1)
    assert h.registry.actors[-1] == Actor(None, "service", "evaluations")


async def test_evaluation_execution_failures(harness: Harness) -> None:
    h = harness
    h.registry.publish(TENANT, V1)

    async def unavailable(call: ModelCall) -> ModelResult:
        raise ModelFailure(ErrorCode.PROVIDER_UNAVAILABLE, processed=False, retryable=True)

    async def unknown(call: ModelCall) -> ModelResult:
        raise ModelFailure(ErrorCode.PROVIDER_OUTCOME_UNKNOWN, processed=None, retryable=False)

    h.gateway.script = [unavailable, unknown]
    first = await _execute(h, _execution())
    assert (first.status_code, first.json()["error"]["details"]) == (
        503,
        [{"field": "run", "issue": "provider_unavailable"}],
    )
    second = await _execute(h, _execution())
    assert (second.status_code, second.json()["error"]["details"]) == (
        409,
        [{"field": "run", "issue": "provider_outcome_unknown"}],
    )
    h.registry.withdraw(TENANT, 1)
    assert (await _execute(h, _execution())).status_code == 403
    assert (await _execute(h, _execution(2))).status_code == 404
    assert (await _execute(h, _execution(purpose="playground"))).status_code == 422
    assert (await _execute(h, _execution(), service="distribution")).status_code == 403
    as_user = await h.client.post("/internal/v1/executions", json=_execution(), headers=h.user())
    assert as_user.status_code == 403
    assert len(h.gateway.calls) == 2


@pytest.mark.parametrize("path", ["/api/v1/runtime/runs", "/internal/v1/runs"])
async def test_served_schema_documents_accepted_and_replayed_launches(
    harness: Harness, path: str
) -> None:
    schema = (await harness.client.get("/openapi.json")).json()
    responses = schema["paths"][path]["post"]["responses"]
    assert sorted(code for code in responses if code.startswith("2")) == ["200", "202"]
