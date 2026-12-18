"""Multi-service steps shared by integration journeys (synthetic data only).

Operations on modules whose contracts are not on integration yet use the operationIds named here;
`gateway.operation` fails with a pointer to this file when a reviewed contract differs.
"""

import uuid
from typing import Any

from agentos_tests.gateway import Client, eventually, expect, tenant_id

T0 = "2026-12-01T09:00:00Z"
T1 = "2026-12-01T09:00:05Z"
SYNTHETIC_RATES = {"input_uncached_per_million": "2", "output_per_million": "8"}
TERMINAL = ("succeeded", "failed", "cancelled", "timed_out")


def coding_sessions_batch(source_id: str, run: str) -> dict[str, Any]:
    """One Claude Code and one Codex session: 1,000 uncached input + 250 output tokens on a
    priced model (USD 0.004 at the synthetic rates), and 400 + 100 on an unpriced model."""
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
                "tokens": {"input_uncached": 1000, "output": 250},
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
    body: dict[str, Any] = expect(
        operator.call(
            "licensing", "createGrant", json={"tenant_id": tenant_id(tenant), "module": module}
        ),
        201,
    )
    return body


def revoke(operator: Client, grant_id: str) -> None:
    expect(operator.call("licensing", "revokeGrant", path={"grant_id": grant_id}), 200)


def price_model(admin: Client, run: str) -> None:
    expect(
        admin.call(
            "finops",
            "createPriceTable",
            json={
                "currency": "USD",
                "effective_from": "2026-01-01T00:00:00Z",
                "rates": [{"provider": "synthetic", "model": priced_model(run), **SYNTHETIC_RATES}],
            },
        ),
        201,
    )


def model_cost(admin: Client, run: str) -> str | None:
    """Estimated cost for this run's priced model, once FinOps has seen its usage."""
    response = admin.call(
        "finops", "getCostBreakdown", params={"group_by": "model", "model": priced_model(run)}
    )
    rows = expect(response, 200)["items"]
    return str(rows[0]["estimated_cost"]) if rows else None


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
    expect(
        builder.call(
            "studio",
            "updateDraft",
            path={"draft_id": draft_id},
            json={"instructions": instructions},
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
