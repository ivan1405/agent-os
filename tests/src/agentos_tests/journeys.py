"""Multi-service steps shared by integration journeys (synthetic data only).

Operations on modules whose contracts are not on integration yet use the operationIds named here;
`gateway.operation` fails with a pointer to this file when a reviewed contract differs.
"""

import uuid
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from decimal import Decimal
from typing import Any

from agentos_tests.gateway import Client, eventually, expect, tenant_id

T0 = "2026-12-01T09:00:00Z"
T1 = "2026-12-01T09:00:05Z"
SYNTHETIC_RATES = {"input_uncached": "2", "output": "8"}
USAGE_WINDOW = {"from": "2026-12-01T00:00:00Z", "until": "2026-12-02T00:00:00Z"}
TERMINAL = ("succeeded", "failed", "cancelled", "timed_out")


def coding_sessions_batch(source_id: str, run: str) -> dict[str, Any]:
    """One Claude Code session reporting every token category (1,000 uncached input, no cache,
    250 output) on a priced model: USD 0.004 at the synthetic rates. One Codex session reporting
    only 400 input + 100 output on an unpriced model, so its cache categories stay unknown."""
    claude, codex = f"cc-{run}", f"cx-{run}"
    return {
        "schema_version": 1,
        "source_id": source_id,
        "sessions": [
            {
                "kind": "claude_code",
                "session_id": claude,
                "project": "synthetic-invoices",
                "started_at": T0,
            },
            {
                "kind": "codex",
                "session_id": codex,
                "project": "synthetic-invoices",
                "started_at": T0,
            },
        ],
        "records": [
            {
                "kind": "claude_code",
                "session_id": claude,
                "record_id": f"{claude}-1",
                "role": "user",
                "occurred_at": T0,
            },
            {
                "kind": "claude_code",
                "session_id": claude,
                "record_id": f"{claude}-2",
                "role": "assistant",
                "occurred_at": T1,
            },
            {
                "kind": "codex",
                "session_id": codex,
                "record_id": f"{codex}-1",
                "role": "tool_call",
                "occurred_at": T1,
                "tool_name": "shell",
            },
        ],
        "usage": [
            {
                "kind": "claude_code",
                "session_id": claude,
                "invocation_id": f"{claude}-inv-1",
                "occurred_at": T1,
                "provider": "synthetic",
                "model": priced_model(run),
                "tokens": {
                    "input_uncached": 1000,
                    "cache_read": 0,
                    "cache_write": 0,
                    "output": 250,
                },
            },
            {
                "kind": "codex",
                "session_id": codex,
                "invocation_id": f"{codex}-inv-1",
                "occurred_at": T1,
                "provider": "synthetic",
                "model": f"synthetic-unpriced-{run}",
                "tokens": {"input_uncached": 400, "output": 100},
            },
        ],
    }


def priced_model(run: str) -> str:
    return f"synthetic-priced-{run}"


def import_sessions(admin: Client, run: str) -> dict[str, Any]:
    source = expect(
        admin.call(
            "ingestion",
            "createSource",
            json={"name": f"Synthetic batch {run}", "kind": "normalized_batch", "enabled": True},
        ),
        201,
    )
    result: dict[str, Any] = expect(
        admin.call("ingestion", "submitBatch", json=coding_sessions_batch(source["id"], run)), 200
    )
    return {"source": source, "result": result}


def grant(operator: Client, tenant: str, module: str) -> dict[str, Any]:
    """Make the tenant's grant for `module` active: create it, or reactivate the one a previous
    run left revoked or suspended, so journeys can rerun on a live stack."""
    return _activate(operator, tenant, module)[1]


def _activate(operator: Client, tenant: str, module: str) -> tuple[bool, dict[str, Any]]:
    created = operator.call(
        "licensing", "createGrant", json={"tenant_id": tenant_id(tenant), "module": module}
    )
    if created.status_code != 409:
        return True, expect(created, 201)
    grants = expect(
        operator.call("licensing", "listGrants", params={"tenant_id": tenant_id(tenant)}), 200
    )["items"]
    existing: dict[str, Any] = next(g for g in grants if g["entitlement"] == module)
    if existing["status"] == "active":
        return False, existing
    reactivated: dict[str, Any] = expect(
        operator.call(
            "licensing",
            "reactivateGrant",
            path={"grant_id": existing["id"]},
            json={"reason": "Synthetic test run"},
        ),
        200,
    )
    return True, reactivated


@contextmanager
def licensed(operator: Client, tenant: str, module: str) -> Iterator[dict[str, Any]]:
    """`module` is licensed for the tenant inside the block; a grant this activated is revoked
    afterwards, and one that was already active is left as it was."""
    activated, body = _activate(operator, tenant, module)
    try:
        yield body
    finally:
        if activated:
            revoke(operator, body["id"])


POLICY_FIELDS = ("name", "require_passing_evaluation", "evaluation_suite_id", "enabled")


@contextmanager
def policy_in_force(admin: Client, body: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """Governance keeps one policy per action and scope: create it, or update the one a previous
    run left, and afterwards restore what was there before (or disable the one created)."""
    created = admin.call("governance", "createPolicy", json=body)
    previous: dict[str, Any] | None = None
    if created.status_code == 409:
        scope = body.get("scope", "*")
        existing = next(
            item
            for item in _policies(admin)
            if (item["action"], item["scope"]) == (body["action"], scope)
        )
        previous = {key: existing[key] for key in POLICY_FIELDS}
        current = expect(
            admin.call(
                "governance",
                "updatePolicy",
                path={"policy_id": existing["id"]},
                json={key: body.get(key, existing[key]) for key in POLICY_FIELDS},
            ),
            200,
        )
    else:
        current = expect(created, 201)
    try:
        yield current
    finally:
        restore = previous or {**{key: current[key] for key in POLICY_FIELDS}, "enabled": False}
        expect(
            admin.call(
                "governance", "updatePolicy", path={"policy_id": current["id"]}, json=restore
            ),
            200,
        )


def _policies(admin: Client) -> Iterator[dict[str, Any]]:
    cursor = None
    while True:
        page = expect(
            admin.call("governance", "listPolicies", params={"cursor": cursor} if cursor else None),
            200,
        )
        yield from page["items"]
        cursor = page["next_cursor"]
        if not cursor:
            return


@contextmanager
def licensed_modules(operator: Client, tenant: str, *modules: str) -> Iterator[None]:
    """Every module in `modules` is licensed for the tenant inside the block (see `licensed`)."""
    with ExitStack() as stack:
        for module in modules:
            stack.enter_context(licensed(operator, tenant, module))
        yield


@contextmanager
def approvals_required(admin: Client, action: str) -> Iterator[None]:
    """Turn on the tenant's Core setting that makes `action` need a governance approval inside
    the block, and restore the previous setting afterwards."""
    before = expect(admin.call("identity", "getCurrentTenantApprovalRequirements"), 200)
    previous = before["required_actions"]
    expect(
        admin.call(
            "identity",
            "setCurrentTenantApprovalRequirements",
            json={"required_actions": sorted({*previous, action})},
        ),
        200,
    )
    try:
        yield
    finally:
        expect(
            admin.call(
                "identity",
                "setCurrentTenantApprovalRequirements",
                json={"required_actions": previous},
            ),
            200,
        )


def revoke(operator: Client, grant_id: str) -> None:
    expect(operator.call("licensing", "revokeGrant", path={"grant_id": grant_id}), 200)


def price_model(admin: Client, run: str) -> None:
    expect(
        admin.call(
            "finops",
            "create_price_version",
            json={
                "provider": "synthetic",
                "model": priced_model(run),
                "currency": "USD",
                "effective_from": "2026-01-01T00:00:00Z",
                "rates": SYNTHETIC_RATES,
            },
        ),
        201,
    )


def model_cost(admin: Client, run: str) -> Decimal | None:
    """Estimated USD cost of this run's priced model, once FinOps has priced its usage."""
    response = admin.call(
        "finops",
        "get_breakdown",
        params={"dimension": "model", "model": priced_model(run), **USAGE_WINDOW},
    )
    rows = expect(response, 200)["items"]
    costs = [cost for row in rows for cost in row["costs"] if cost["currency"] == "USD"]
    return Decimal(costs[0]["estimated"]) if costs else None


def backfill(admin: Client, mode: str) -> dict[str, Any]:
    """Backfill USAGE_WINDOW and wait until the worker has finished it."""
    queued = expect(
        admin.call("finops", "request_backfill", json={**USAGE_WINDOW, "mode": mode}), 202
    )

    def finished() -> dict[str, Any] | None:
        body: dict[str, Any] = expect(
            admin.call("finops", "get_backfill", path={"backfill_id": queued["id"]}), 200
        )
        return None if body["status"] in ("queued", "running") else body

    return eventually(finished)


def cost_lines(admin: Client, run: str) -> list[dict[str, Any]]:
    """FinOps cost lines of this run's priced model in USAGE_WINDOW, whatever their basis."""
    params = {**USAGE_WINDOW, "provider": "synthetic", "model": priced_model(run)}
    lines: list[dict[str, Any]] = expect(
        admin.call("finops", "list_cost_lines", params=params), 200
    )["items"]
    return lines


def reprice(admin: Client, run: str) -> dict[str, Any]:
    """Reprice this run's priced model in USAGE_WINDOW (synchronous, audited)."""
    body: dict[str, Any] = expect(
        admin.call(
            "finops",
            "run_repricing",
            json={
                **USAGE_WINDOW,
                "provider": "synthetic",
                "model": priced_model(run),
                "reason": "Synthetic price version added after the usage arrived",
            },
        ),
        201,
    )
    return body


def publish_native(builder: Client, name: str, instructions: str) -> dict[str, Any]:
    """Create a Studio draft and publish it; returns the published version reference."""
    draft = expect(
        builder.call(
            "studio",
            "createDraft",
            json={
                "name": name,
                "description": "Synthetic native agent for tests.",
                "instructions": instructions,
                "model": {"provider": "local", "model": "deterministic"},
                "tools": [],
                "input_schema": {
                    "type": "object",
                    "required": ["text"],
                    "properties": {"text": {"type": "string"}},
                },
                "test_inputs": [{"text": "Taxi receipt 12.50"}],
            },
        ),
        201,
    )
    published: dict[str, Any] = expect(
        builder.call("studio", "publishDraft", path={"draft_id": draft["id"]}), 201
    )
    return {**published, "draft_id": draft["id"]}


def publish_revision(builder: Client, draft_id: str, instructions: str) -> dict[str, Any]:
    """Edit the draft (optimistic concurrency: If-Match with its current ETag) and publish it."""
    current = builder.call("studio", "getDraft", path={"draft_id": draft_id})
    expect(current, 200)
    expect(
        builder.call(
            "studio",
            "updateDraft",
            path={"draft_id": draft_id},
            json={"instructions": instructions},
            headers={"If-Match": current.headers["ETag"]},
        ),
        200,
    )
    published: dict[str, Any] = expect(
        builder.call("studio", "publishDraft", path={"draft_id": draft_id}), 201
    )
    return published


def run_to_completion(user: Client, agent_id: str, version: int, text: str) -> dict[str, Any]:
    run = expect(
        user.call(
            "runtime",
            "createRun",
            json={
                "agent_id": agent_id,
                "agent_version": version,
                "input": {"text": text},
                "mode": "playground",
            },
        ),
        202,
    )

    def finished() -> dict[str, Any] | None:
        body: dict[str, Any] = expect(
            user.call("runtime", "getRun", path={"run_id": run["id"]}), 200
        )
        return body if body["status"] in TERMINAL else None

    return eventually(finished)


EXPENSE_CASES = {"taxi": ("Taxi receipt 12.50", "travel"), "lunch": ("Team lunch 48.00", "meals")}


def create_dataset(builder: Client, agent_id: str) -> dict[str, Any]:
    """A two-case exact_match@1 dataset; returns its id and the case id per case name."""
    dataset = expect(
        builder.call(
            "evaluations",
            "createDataset",
            json={"agent_id": agent_id, "name": f"Expense categories {uuid.uuid4().hex[:8]}"},
        ),
        201,
    )
    cases = {}
    for name, (text, expected) in EXPENSE_CASES.items():
        check = {"kind": "exact_match", "version": 1, "spec": {"expected": expected, "trim": True}}
        case = expect(
            builder.call(
                "evaluations",
                "addCase",
                path={"dataset_id": dataset["id"]},
                json={"name": name, "input": {"text": text}, "check": check},
            ),
            201,
        )
        cases[name] = case["id"]
    return {"id": dataset["id"], "cases": cases}


def score(
    builder: Client, dataset: dict[str, Any], version: int, outputs: dict[str, str]
) -> dict[str, Any]:
    """Score supplied outputs (by case name) for one exact version; the run finishes synchronously."""
    run: dict[str, Any] = expect(
        builder.call(
            "evaluations",
            "createRun",
            json={
                "dataset_id": dataset["id"],
                "agent_version": version,
                "mode": "supplied",
                "outputs": [
                    {"case_id": dataset["cases"][name], "output": text}
                    for name, text in outputs.items()
                ],
            },
        ),
        201,
    )
    return run
