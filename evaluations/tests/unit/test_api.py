"""HTTP behaviour decided before the database is touched (the database is unreachable)."""

import httpx

from tests.conftest import ADA, ALAN, GRACE, NORTHWIND, FakePlatform

API = "/api/v1/evaluations"
DATASET = "da7a0000-0000-4000-8000-000000000001"
CASE = "ca5e0000-0000-4000-8000-000000000001"
AGENT = "7a1b2c3d-0000-4000-8000-00000000000a"


async def test_live_needs_no_dependency_and_ready_reports_the_database(
    client: httpx.AsyncClient,
) -> None:
    live = await client.get("/health/live")
    assert (live.status_code, live.json()) == (200, {"status": "ok"})
    assert (await client.get("/health/ready")).status_code == 503


async def test_sign_in_is_required(client: httpx.AsyncClient) -> None:
    response = await client.get(f"{API}/datasets")
    assert (response.status_code, response.json()["error"]["code"]) == (401, "unauthenticated")


async def test_checks_catalog(client: httpx.AsyncClient, platform: FakePlatform) -> None:
    response = await client.get(f"{API}/checks", headers=platform.user(ALAN, NORTHWIND, "viewer"))
    assert [(c["kind"], c["version"]) for c in response.json()["items"]] == [
        ("exact_match", 1),
        ("structured_fields", 1),
    ]


async def test_roles_follow_the_manifest(client: httpx.AsyncClient, platform: FakePlatform) -> None:
    viewer = platform.user(ALAN, NORTHWIND, "viewer")
    builder = platform.user(GRACE, NORTHWIND, "builder")
    attempts = [
        await client.post(f"{API}/datasets", json={"agent_id": AGENT, "name": "x"}, headers=viewer),
        await client.post(
            f"{API}/runs", json={"dataset_id": DATASET, "agent_version": 1}, headers=viewer
        ),
        await client.post(
            f"{API}/runs",
            json={
                "dataset_id": DATASET,
                "agent_version": 1,
                "mode": "live",
                "authorize_live_execution": True,
            },
            headers=builder,
        ),
    ]
    assert [(r.status_code, r.json()["error"]["code"]) for r in attempts] == [
        (403, "forbidden")
    ] * 3
    assert attempts[2].json()["error"]["message"] == "Live evaluation needs an admin."


async def test_duplicate_outputs_are_rejected(
    client: httpx.AsyncClient, platform: FakePlatform
) -> None:
    response = await client.post(
        f"{API}/runs",
        json={
            "dataset_id": DATASET,
            "agent_version": 1,
            "outputs": [{"case_id": CASE, "output": "a"}, {"case_id": CASE, "output": "b"}],
        },
        headers=platform.user(GRACE, NORTHWIND, "builder"),
    )
    assert response.status_code == 422
    assert response.json()["error"]["details"] == [
        {"field": "outputs", "issue": "duplicate case_id"}
    ]


async def test_routes_need_the_evaluations_license(
    client: httpx.AsyncClient, platform: FakePlatform
) -> None:
    admin = platform.user(ADA, NORTHWIND, "admin")
    platform.licenses[(NORTHWIND, "evaluations")] = "revoked"
    revoked = await client.get(f"{API}/runs", headers=admin)
    platform.licensing_down = True
    down = await client.get(f"{API}/runs", headers=admin)
    assert [(r.status_code, r.json()["error"]["code"]) for r in (revoked, down)] == [
        (403, "module_not_licensed"),
        (503, "dependency_unavailable"),
    ]
