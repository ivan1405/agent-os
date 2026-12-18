import asyncio
from typing import Any

import httpx

from tests.conftest import ADMIN, BUILDER, OTHER_TENANT, TENANT, VIEWER
from tests.integration.harness import DRAFT, Studio

MISSING = [
    {"field": "description", "issue": "required"},
    {"field": "instructions", "issue": "required"},
    {"field": "model", "issue": "required"},
    {"field": "input_schema", "issue": "required"},
]


def code(response: httpx.Response) -> tuple[int, str]:
    return response.status_code, response.json()["error"]["code"]


async def test_create_returns_the_draft_with_etag_and_validation(studio: Studio) -> None:
    response = await studio.create()
    assert response.status_code == 201
    body = response.json()
    assert response.headers["etag"] == '"1"'
    assert response.headers["location"] == f"/api/v1/studio/drafts/{body['id']}"
    stable = {k: v for k, v in body.items() if k not in ("id", "created_at", "updated_at")}
    assert stable == {
        **DRAFT,
        "revision": 1,
        "visibility": "tenant",
        "agent_id": None,
        "latest_version": None,
        "created_by": BUILDER,
        "updated_by": BUILDER,
        "validation": {"valid": True, "problems": []},
    }
    fetched = await studio.client.get(f"/api/v1/studio/drafts/{body['id']}", headers=studio.user())
    assert fetched.status_code == 200
    assert fetched.headers["etag"] == '"1"'
    assert fetched.json() == body


async def test_incomplete_draft_is_saved_and_reports_what_blocks_publishing(
    studio: Studio,
) -> None:
    response = await studio.client.post(
        "/api/v1/studio/drafts", json={"name": "Half done"}, headers=studio.user()
    )
    assert response.status_code == 201
    assert response.json()["validation"] == {"valid": False, "problems": MISSING}
    validated = await studio.client.post(
        f"/api/v1/studio/drafts/{response.json()['id']}/validate", headers=studio.user()
    )
    assert validated.json() == {"revision": 1, "valid": False, "problems": MISSING}


async def test_another_tenants_draft_does_not_exist(studio: Studio) -> None:
    draft = await studio.draft()
    other = studio.user(tenant=OTHER_TENANT)
    path = f"/api/v1/studio/drafts/{draft['id']}"
    responses = [
        await studio.client.get(path, headers=other),
        await studio.patch(draft["id"], {"name": "Taken"}, '"1"', headers=other),
        await studio.client.post(f"{path}/validate", headers=other),
        await studio.publish(draft["id"], headers=other),
        await studio.client.get(f"{path}/versions", headers=other),
    ]
    assert [code(r) for r in responses] == [(404, "not_found")] * 5
    listing = await studio.client.get("/api/v1/studio/drafts", headers=other)
    assert listing.json() == {"items": [], "next_cursor": None}
    assert studio.registry.calls == []
    unchanged = await studio.client.get(path, headers=studio.user())
    assert unchanged.json()["name"] == "Expense categorizer"


async def test_edits_require_the_current_etag(studio: Studio) -> None:
    draft = await studio.draft()
    change = {"instructions": "Answer with the category and the amount."}
    missing = await studio.patch(draft["id"], change, None)
    assert code(missing) == (428, "precondition_failed")
    weak = await studio.patch(draft["id"], change, 'W/"1"')
    assert code(weak) == (412, "precondition_failed")
    ok = await studio.patch(draft["id"], change, '"1"')
    assert ok.status_code == 200
    assert ok.headers["etag"] == '"2"'
    assert (ok.json()["revision"], ok.json()["instructions"], ok.json()["name"]) == (
        2,
        "Answer with the category and the amount.",
        "Expense categorizer",
    )
    stale = await studio.patch(draft["id"], {"name": "Lost update"}, '"1"')
    assert code(stale) == (412, "precondition_failed")
    assert stale.json()["error"]["details"] == [{"field": "If-Match", "issue": "stale"}]
    current = await studio.client.get(f"/api/v1/studio/drafts/{draft['id']}", headers=studio.user())
    assert (current.json()["revision"], current.json()["name"]) == (2, "Expense categorizer")


async def test_two_editors_from_the_same_revision_cannot_both_win(studio: Studio) -> None:
    draft = await studio.draft()
    a, b = await asyncio.gather(
        studio.patch(draft["id"], {"instructions": "From editor A."}, '"1"'),
        studio.patch(
            draft["id"],
            {"description": "From editor B."},
            '"1"',
            headers=studio.user(sub=ADMIN, role="admin"),
        ),
    )
    assert sorted([a.status_code, b.status_code]) == [200, 412]
    final = await studio.client.get(f"/api/v1/studio/drafts/{draft['id']}", headers=studio.user())
    assert final.json()["revision"] == 2
    changed = [
        final.json()["instructions"] == "From editor A.",
        final.json()["description"] == "From editor B.",
    ]
    assert sorted(changed) == [False, True]


async def test_credentials_are_rejected_never_stored_and_never_echoed(studio: Studio) -> None:
    secret = "sk-synthetic" + "0123456789abcdef"
    response = await studio.create(instructions=f"Call the API with {secret}.")
    assert code(response) == (422, "validation_failed")
    assert response.json()["error"]["details"] == [
        {"field": "instructions", "issue": "credential_not_allowed"}
    ]
    assert secret not in response.text
    listing = await studio.client.get("/api/v1/studio/drafts", headers=studio.user())
    assert listing.json()["items"] == []

    draft = await studio.draft()
    model = {"provider": "openai", "model": "gpt-4o-mini", "parameters": {"api_key": "synthetic"}}
    patched = await studio.patch(draft["id"], {"model": model}, '"1"')
    assert code(patched) == (422, "validation_failed")
    assert patched.json()["error"]["details"] == [
        {"field": "model.parameters.api_key", "issue": "credential_not_allowed"}
    ]
    current = await studio.client.get(f"/api/v1/studio/drafts/{draft['id']}", headers=studio.user())
    assert (current.json()["revision"], current.json()["model"]) == (1, DRAFT["model"])


async def test_null_is_only_accepted_for_model_and_input_schema(studio: Studio) -> None:
    draft = await studio.draft()
    rejected = await studio.patch(draft["id"], {"name": None, "tools": None}, '"1"')
    assert code(rejected) == (422, "validation_failed")
    assert rejected.json()["error"]["details"] == [
        {"field": "name", "issue": "must_not_be_null"},
        {"field": "tools", "issue": "must_not_be_null"},
    ]
    cleared = await studio.patch(draft["id"], {"model": None, "input_schema": None}, '"1"')
    assert cleared.status_code == 200
    assert cleared.json()["validation"] == {
        "valid": False,
        "problems": [
            {"field": "model", "issue": "required"},
            {"field": "input_schema", "issue": "required"},
        ],
    }


async def test_viewers_and_unlicensed_tenants_are_denied(studio: Studio) -> None:
    viewer = await studio.client.get(
        "/api/v1/studio/drafts", headers=studio.user(sub=VIEWER, role="viewer")
    )
    assert code(viewer) == (403, "forbidden")
    studio.core.entitlements[(str(TENANT), "studio")] = "suspended"
    unlicensed = await studio.client.get("/api/v1/studio/drafts", headers=studio.user())
    assert code(unlicensed) == (403, "module_not_licensed")
    studio.core.entitlements.clear()
    studio.core.licensing_status = 503
    unreachable = await studio.client.get("/api/v1/studio/drafts", headers=studio.user())
    assert code(unreachable) == (503, "dependency_unavailable")


async def test_list_is_newest_first_with_a_tenant_bound_cursor(studio: Studio) -> None:
    for index in range(3):
        await studio.draft(name=f"Agent {index}")
    first = await studio.client.get("/api/v1/studio/drafts?limit=2", headers=studio.user())
    names: list[Any] = [item["name"] for item in first.json()["items"]]
    assert names == ["Agent 2", "Agent 1"]
    cursor = first.json()["next_cursor"]
    second = await studio.client.get(
        "/api/v1/studio/drafts", params={"cursor": cursor, "limit": 2}, headers=studio.user()
    )
    assert [item["name"] for item in second.json()["items"]] == ["Agent 0"]
    assert second.json()["next_cursor"] is None
    foreign = await studio.client.get(
        "/api/v1/studio/drafts",
        params={"cursor": cursor},
        headers=studio.user(tenant=OTHER_TENANT),
    )
    assert code(foreign) == (400, "bad_request")
    tampered = await studio.client.get(
        "/api/v1/studio/drafts", params={"cursor": cursor[:-2] + "AA"}, headers=studio.user()
    )
    assert code(tampered) == (400, "bad_request")


async def test_authoring_options(studio: Studio) -> None:
    response = await studio.client.get("/api/v1/studio/options", headers=studio.user())
    assert response.json() == {
        "providers": ["local", "openai", "anthropic"],
        "local_models": ["deterministic", "sim-small", "sim-large"],
        "tools": ["catalog.search"],
        "parameters": {
            "temperature": {"minimum": 0, "maximum": 2, "integer": False},
            "max_output_tokens": {"minimum": 1, "maximum": 32768, "integer": True},
            "timeout_ms": {"minimum": 100, "maximum": 600000, "integer": True},
        },
        "visibility": ["private", "restricted", "tenant"],
    }
