"""Datasets, supplied and live runs, regressions and isolation against PostgreSQL 17."""

import json
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine

from agentos_evaluations.adapters.tables import agent_versions, event_inbox
from agentos_evaluations.application.service import EvaluationsService
from tests.conftest import ADA, CONTOSO, GRACE, MAYA, NORTHWIND, FakePlatform, FakeRunner
from tests.integration.conftest import (
    AGENT,
    DIGEST_V1,
    DIGEST_V2,
    outbox,
    validate_event,
    version_event,
)

API = "/api/v1/evaluations"
FIXTURE: dict[str, Any] = json.loads(
    (Path(__file__).resolve().parents[2] / "examples/refund-triage.json").read_text()
)
CASE_NAMES = [case["name"] for case in FIXTURE["cases"]]


async def seed(client: httpx.AsyncClient, platform: FakePlatform) -> tuple[str, list[str]]:
    headers = platform.user(GRACE, NORTHWIND, "builder")
    dataset = await client.post(
        f"{API}/datasets", json={"agent_id": str(AGENT), **FIXTURE["dataset"]}, headers=headers
    )
    assert dataset.status_code == 201, dataset.text
    ids = []
    for case in FIXTURE["cases"]:
        created = await client.post(
            f"{API}/datasets/{dataset.json()['id']}/cases", json=case, headers=headers
        )
        assert created.status_code == 201, created.text
        ids.append(created.json()["id"])
    return dataset.json()["id"], ids


async def supplied_run(
    client: httpx.AsyncClient,
    platform: FakePlatform,
    dataset_id: str,
    case_ids: list[str],
    version: int,
    outputs: list[Any] | None = None,
    headers: dict[str, str] | None = None,
) -> httpx.Response:
    values = FIXTURE["outputs"][str(version)] if outputs is None else outputs
    body = {
        "dataset_id": dataset_id,
        "agent_version": version,
        "outputs": [{"case_id": c, "output": o} for c, o in zip(case_ids, values, strict=False)],
    }
    return await client.post(
        f"{API}/runs",
        json=body,
        headers={**platform.user(GRACE, NORTHWIND, "builder"), **(headers or {})},
    )


def statuses(run: dict[str, Any]) -> list[tuple[str, str, list[dict[str, str]]]]:
    return [(r["case_name"], r["status"], r["issues"]) for r in run["results"]]


def error(response: httpx.Response) -> tuple[int, str, list[dict[str, str]]]:
    body = response.json()["error"]
    return response.status_code, body["code"], body.get("details", [])


async def test_supplied_outputs_are_scored_without_runtime(
    client: httpx.AsyncClient, platform: FakePlatform, runner: FakeRunner, engine: AsyncEngine
) -> None:
    dataset_id, case_ids = await seed(client, platform)
    response = await supplied_run(client, platform, dataset_id, case_ids, 1)
    run = response.json()
    assert response.status_code == 201, response.text
    assert {k: run[k] for k in ("mode", "outcome", "total", "passed", "pass_rate")} == {
        "mode": "supplied",
        "outcome": "passed",
        "total": 3,
        "passed": 3,
        "pass_rate": "1.0000",
    }
    assert (run["dataset_revision"], run["agent_digest"]) == (4, None)
    assert statuses(run) == [(name, "passed", []) for name in CASE_NAMES]
    assert runner.calls == []

    events = await outbox(engine)
    assert len(events) == 1
    validate_event(events[0])
    assert (events[0]["id"], events[0]["producer"]) == (run["id"], "evaluations")
    assert events[0]["data"] == {
        "evaluation_id": run["id"],
        "agent_id": str(AGENT),
        "agent_version": 1,
        "suite_id": dataset_id,
        "outcome": "passed",
        "passed": 3,
        "failed": 0,
        "errored": 0,
        "pass_rate": "1.0000",
        "mode": "supplied",
    }
    assert "Refund approved" not in json.dumps(events)


async def test_deliberately_failing_case_shows_up_as_a_regression(
    client: httpx.AsyncClient, platform: FakePlatform, engine: AsyncEngine
) -> None:
    dataset_id, case_ids = await seed(client, platform)
    await supplied_run(client, platform, dataset_id, case_ids, 1)
    v2 = (await supplied_run(client, platform, dataset_id, case_ids, 2)).json()
    assert (v2["outcome"], v2["passed"], v2["failed"], v2["pass_rate"]) == (
        "failed",
        2,
        1,
        "0.6667",
    )
    assert statuses(v2) == [
        ("Broken item gets a refund", "passed", []),
        ("Double charge is refunded in EUR", "passed", []),
        ("Gift cards escalate to a human", "failed", [{"field": "output", "issue": "mismatch"}]),
    ]

    viewer = platform.user(GRACE, NORTHWIND, "viewer")
    comparison = await client.get(
        f"{API}/datasets/{dataset_id}/comparison",
        params={"baseline_version": 1, "candidate_version": 2},
        headers=viewer,
    )
    body = comparison.json()
    assert (body["regressed"], body["fixed"], body["pass_rate_delta"]) == (1, 0, "-0.3333")
    assert [
        (c["case_name"], c["baseline"], c["candidate"], c["change"]) for c in body["cases"]
    ] == [
        ("Broken item gets a refund", "passed", "passed", "still_passing"),
        ("Double charge is refunded in EUR", "passed", "passed", "still_passing"),
        ("Gift cards escalate to a human", "passed", "failed", "regressed"),
    ]
    missing = await client.get(
        f"{API}/datasets/{dataset_id}/comparison",
        params={"baseline_version": 1, "candidate_version": 3},
        headers=viewer,
    )
    assert error(missing) == (
        412,
        "precondition_failed",
        [{"field": "agent_version", "issue": "not_evaluated"}],
    )
    events = await outbox(engine)
    assert [(e["data"]["agent_version"], e["data"]["outcome"]) for e in events] == [
        (1, "passed"),
        (2, "failed"),
    ]


async def test_a_case_without_output_is_errored(
    client: httpx.AsyncClient, platform: FakePlatform
) -> None:
    dataset_id, case_ids = await seed(client, platform)
    outputs = FIXTURE["outputs"]["1"][:2]
    run = (await supplied_run(client, platform, dataset_id, case_ids, 1, outputs)).json()
    assert (run["outcome"], run["errored"], run["pass_rate"]) == ("error", 1, "0.6667")
    assert (run["results"][2]["status"], run["results"][2]["output_digest"]) == ("errored", None)
    assert run["results"][2]["issues"] == [{"field": "output", "issue": "missing"}]


async def test_live_runs_need_authorization_licence_and_a_published_version(
    client: httpx.AsyncClient,
    platform: FakePlatform,
    runner: FakeRunner,
    service: EvaluationsService,
    engine: AsyncEngine,
) -> None:
    dataset_id, _ = await seed(client, platform)
    admin = platform.user(ADA, NORTHWIND, "admin")
    body = {"dataset_id": dataset_id, "agent_version": 1, "mode": "live"}

    unauthorized = await client.post(f"{API}/runs", json=body, headers=admin)
    assert error(unauthorized) == (
        422,
        "validation_failed",
        [{"field": "authorize_live_execution", "issue": "must be true to execute the agent"}],
    )
    body["authorize_live_execution"] = True
    platform.licenses[(NORTHWIND, "runtime")] = "none"
    unlicensed = await client.post(f"{API}/runs", json=body, headers=admin)
    assert error(unlicensed)[:2] == (403, "module_not_licensed")
    platform.licenses[(NORTHWIND, "runtime")] = "active"
    unpublished = await client.post(f"{API}/runs", json=body, headers=admin)
    assert error(unpublished) == (
        412,
        "precondition_failed",
        [{"field": "agent_version", "issue": "version_not_published"}],
    )

    await service.on_version_published(version_event(1, DIGEST_V1))
    runner.down = True
    down = await client.post(f"{API}/runs", json=body, headers=admin)
    assert error(down)[:2] == (503, "dependency_unavailable")
    assert await outbox(engine) == []
    assert runner.calls == [(NORTHWIND, AGENT, 1)]

    runner.down = False
    runner.answers = {
        json.dumps(case["input"], sort_keys=True): output
        for case, output in zip(FIXTURE["cases"][:2], FIXTURE["outputs"]["1"], strict=False)
    }
    live = await client.post(f"{API}/runs", json=body, headers=admin)
    run = live.json()
    assert live.status_code == 201, live.text
    assert (run["mode"], run["agent_digest"], run["outcome"], run["pass_rate"]) == (
        "live",
        DIGEST_V1,
        "error",
        "0.6667",
    )
    assert [r["status"] for r in run["results"]] == ["passed", "passed", "errored"]
    assert runner.calls[1:] == [(NORTHWIND, AGENT, 1)] * 3
    events = await outbox(engine)
    assert (events[0]["data"]["mode"], events[0]["data"]["errored"]) == ("live", 1)


async def test_other_tenants_ids_return_404(
    client: httpx.AsyncClient, platform: FakePlatform
) -> None:
    dataset_id, case_ids = await seed(client, platform)
    run = (await supplied_run(client, platform, dataset_id, case_ids, 1)).json()
    maya = platform.user(MAYA, CONTOSO, "admin")
    case = FIXTURE["cases"][0]
    attempts = [
        await client.get(f"{API}/datasets/{dataset_id}", headers=maya),
        await client.put(f"{API}/datasets/{dataset_id}", json={"name": "x"}, headers=maya),
        await client.get(f"{API}/datasets/{dataset_id}/cases", headers=maya),
        await client.post(f"{API}/datasets/{dataset_id}/cases", json=case, headers=maya),
        await client.delete(f"{API}/datasets/{dataset_id}/cases/{case_ids[0]}", headers=maya),
        await client.post(
            f"{API}/runs", json={"dataset_id": dataset_id, "agent_version": 1}, headers=maya
        ),
        await client.get(f"{API}/runs/{run['id']}", headers=maya),
        await client.get(
            f"{API}/datasets/{dataset_id}/comparison",
            params={"baseline_version": 1, "candidate_version": 1},
            headers=maya,
        ),
    ]
    assert [error(r)[:2] for r in attempts] == [(404, "not_found")] * 8
    datasets = await client.get(f"{API}/datasets", headers=maya)
    runs = await client.get(f"{API}/runs", headers=maya)
    assert (datasets.json(), runs.json()) == (
        {"items": [], "next_cursor": None},
        {"items": [], "next_cursor": None},
    )


async def test_cases_are_validated_and_archived(
    client: httpx.AsyncClient, platform: FakePlatform
) -> None:
    dataset_id, case_ids = await seed(client, platform)
    builder = platform.user(GRACE, NORTHWIND, "builder")
    cases = f"{API}/datasets/{dataset_id}/cases"
    bad_spec = await client.post(
        cases,
        json={
            "name": "bad",
            "input": "x",
            "check": {"kind": "exact_match", "version": 1, "spec": {"expected": 3}},
        },
        headers=builder,
    )
    unsupported = await client.post(
        cases,
        json={"name": "fuzzy", "input": "x", "check": {"kind": "fuzzy", "version": 1, "spec": {}}},
        headers=builder,
    )
    duplicate = await client.post(cases, json=FIXTURE["cases"][0], headers=builder)
    assert [error(r) for r in (bad_spec, unsupported)] == [
        (422, "validation_failed", [{"field": "check.expected", "issue": "must be a string"}]),
        (422, "validation_failed", [{"field": "check.kind", "issue": "unsupported check fuzzy@1"}]),
    ]
    assert error(duplicate)[:2] == (409, "conflict")

    archived = await client.delete(f"{cases}/{case_ids[2]}", headers=builder)
    assert archived.status_code == 204
    dataset = (await client.get(f"{API}/datasets/{dataset_id}", headers=builder)).json()
    assert (dataset["revision"], dataset["case_count"]) == (5, 2)
    everything = (
        await client.get(cases, params={"include_archived": True}, headers=builder)
    ).json()
    assert [(c["name"], c["archived"]) for c in everything["items"]] == [
        ("Broken item gets a refund", False),
        ("Double charge is refunded in EUR", False),
        ("Gift cards escalate to a human", True),
    ]
    stale = await supplied_run(client, platform, dataset_id, case_ids, 1)
    assert error(stale) == (
        422,
        "validation_failed",
        [{"field": "outputs", "issue": "unknown or archived case"}],
    )
    run = (await supplied_run(client, platform, dataset_id, case_ids[:2], 1)).json()
    assert (run["total"], run["pass_rate"], run["dataset_revision"]) == (2, "1.0000", 5)

    empty = await client.post(
        f"{API}/datasets", json={"agent_id": str(AGENT), "name": "Empty"}, headers=builder
    )
    no_cases = await client.post(
        f"{API}/runs", json={"dataset_id": empty.json()["id"], "agent_version": 1}, headers=builder
    )
    assert error(no_cases) == (
        422,
        "validation_failed",
        [{"field": "dataset_id", "issue": "has no active cases"}],
    )


async def test_runs_are_idempotent_and_paged(
    client: httpx.AsyncClient, platform: FakePlatform, engine: AsyncEngine
) -> None:
    dataset_id, case_ids = await seed(client, platform)
    key = {"Idempotency-Key": "evaluation-run-0001"}
    first = await supplied_run(client, platform, dataset_id, case_ids, 1, headers=key)
    replay = await supplied_run(client, platform, dataset_id, case_ids, 1, headers=key)
    changed = await supplied_run(client, platform, dataset_id, case_ids, 2, headers=key)
    assert (first.status_code, replay.status_code) == (201, 201)
    assert replay.json()["id"] == first.json()["id"]
    assert replay.json()["results"] == first.json()["results"]
    assert error(changed)[:2] == (409, "conflict")
    assert len(await outbox(engine)) == 1

    await supplied_run(client, platform, dataset_id, case_ids, 2)
    await supplied_run(client, platform, dataset_id, case_ids, 3, FIXTURE["outputs"]["1"])
    viewer = platform.user(GRACE, NORTHWIND, "viewer")
    page1 = (await client.get(f"{API}/runs", params={"limit": 2}, headers=viewer)).json()
    assert [r["agent_version"] for r in page1["items"]] == [3, 2]
    assert "results" not in page1["items"][0]
    page2 = (
        await client.get(
            f"{API}/runs", params={"limit": 2, "cursor": page1["next_cursor"]}, headers=viewer
        )
    ).json()
    assert ([r["agent_version"] for r in page2["items"]], page2["next_cursor"]) == ([1], None)
    only_v2 = (await client.get(f"{API}/runs", params={"agent_version": 2}, headers=viewer)).json()
    assert [(r["agent_version"], r["outcome"]) for r in only_v2["items"]] == [(2, "failed")]


async def test_redelivered_version_events_are_processed_once(
    service: EvaluationsService, engine: AsyncEngine
) -> None:
    event = version_event(1, DIGEST_V1)
    await service.on_version_published(event)
    await service.on_version_published(event)
    await service.on_version_published(version_event(1, DIGEST_V2))
    async with engine.connect() as conn:
        digests = (await conn.execute(select(agent_versions.c.digest))).scalars().all()
        claimed = await conn.scalar(select(func.count()).select_from(event_inbox))
    assert (digests, claimed) == ([DIGEST_V1], 2)
