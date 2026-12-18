import asyncio
from uuid import UUID

import httpx

from agentos_studio.application.ports import RegistryRejected, RegistryUnavailable
from tests.conftest import BUILDER, OTHER_TENANT, TENANT
from tests.integration.harness import DRAFT, Studio

NEW_INSTRUCTIONS = "Answer with the category and the amount."


def code(response: httpx.Response) -> tuple[int, str]:
    return response.status_code, response.json()["error"]["code"]


async def test_publish_then_edit_and_publish_creates_versions_1_and_2(studio: Studio) -> None:
    draft = await studio.draft()
    first = await studio.publish(draft["id"], key="publish-1", if_match='"1"')
    assert first.status_code == 201
    v1 = first.json()
    agent_id = UUID(v1["agent_id"])
    assert v1 == {
        "draft_id": draft["id"],
        "draft_revision": 1,
        "kind": "publish",
        "reverted_from": None,
        "agent_id": str(agent_id),
        "version": 1,
        "digest": v1["digest"],
        "published_by": BUILDER,
        "published_at": "2026-12-18T20:00:00Z",
    }
    assert studio.registry.registrations[agent_id] == {
        "tenant_id": str(TENANT),
        "owner_id": BUILDER,
        "created_by": BUILDER,
        "name": "Expense categorizer",
        "description": "Synthetic native agent for tests.",
        "tags": [],
        "capabilities": [],
        "visibility": "tenant",
    }
    assert studio.registry.bodies[(agent_id, 1)] == {
        "tenant_id": str(TENANT),
        "published_by": BUILDER,
        "published_by_role": "builder",
        "snapshot": {
            "instructions": "Answer with the expense category of the receipt.",
            "model": {
                "provider": "local",
                "name": "deterministic",
                "parameters": {"max_output_tokens": 256},
            },
            "tools": ["catalog.search"],
            "input_schema": DRAFT["input_schema"],
            "pricing_ref": None,
            "capabilities": [],
        },
        "source_ref": {"draft_id": draft["id"], "draft_revision": 1},
    }

    edited = await studio.patch(draft["id"], {"instructions": NEW_INSTRUCTIONS}, '"1"')
    assert edited.status_code == 200
    second = await studio.publish(draft["id"], key="publish-2", if_match='"2"')
    assert second.status_code == 201
    assert (second.json()["agent_id"], second.json()["version"]) == (str(agent_id), 2)
    assert second.json()["draft_revision"] == 2
    assert second.json()["digest"] != v1["digest"]
    assert studio.registry.snapshot(agent_id, 1)["instructions"] == DRAFT["instructions"]
    assert studio.registry.snapshot(agent_id, 2)["instructions"] == NEW_INSTRUCTIONS
    assert studio.registry.calls == ["create_agent", "publish_version", "publish_version"]

    current = await studio.client.get(f"/api/v1/studio/drafts/{draft['id']}", headers=studio.user())
    assert (current.json()["agent_id"], current.json()["latest_version"]) == (str(agent_id), 2)
    versions = await studio.client.get(
        f"/api/v1/studio/drafts/{draft['id']}/versions?limit=1", headers=studio.user()
    )
    assert [item["version"] for item in versions.json()["items"]] == [2]
    rest = await studio.client.get(
        f"/api/v1/studio/drafts/{draft['id']}/versions",
        params={"cursor": versions.json()["next_cursor"]},
        headers=studio.user(),
    )
    assert rest.json() == {"items": [v1], "next_cursor": None}


async def test_a_repeated_key_returns_the_same_version_once(studio: Studio) -> None:
    draft = await studio.draft()
    first = await studio.publish(draft["id"], key="same-key")
    await studio.patch(draft["id"], {"instructions": NEW_INSTRUCTIONS}, '"1"')
    replay = await studio.publish(draft["id"], key="same-key")
    assert replay.status_code == 200
    assert replay.json() == first.json()
    assert studio.registry.calls == ["create_agent", "publish_version"]

    a, b = await asyncio.gather(
        studio.publish(draft["id"], key="parallel-key"),
        studio.publish(draft["id"], key="parallel-key"),
    )
    assert sorted([a.status_code, b.status_code]) == [200, 201]
    assert a.json() == b.json()
    assert a.json()["version"] == 2
    assert len(studio.registry.bodies) == 2


async def test_a_lost_registry_response_is_retried_without_a_second_version(
    studio: Studio,
) -> None:
    draft = await studio.draft()
    studio.registry.lose_next_response = True
    lost = await studio.publish(draft["id"], key="retry-key")
    assert code(lost) == (503, "dependency_unavailable")
    retried = await studio.publish(draft["id"], key="retry-key")
    assert retried.status_code == 201
    assert retried.json()["version"] == 1
    assert list(studio.registry.bodies) == [(UUID(retried.json()["agent_id"]), 1)]
    assert studio.registry.calls == ["create_agent", "publish_version", "publish_version"]


async def test_editing_continues_while_the_registry_is_down(studio: Studio) -> None:
    draft = await studio.draft()
    studio.registry.failures = [RegistryUnavailable()]
    down = await studio.publish(draft["id"], key="down-key")
    assert code(down) == (503, "dependency_unavailable")
    edited = await studio.patch(draft["id"], {"instructions": NEW_INSTRUCTIONS}, '"1"')
    assert edited.status_code == 200
    # The key stands for the recorded request: retrying it publishes revision 1, not the edit.
    retried = await studio.publish(draft["id"], key="down-key")
    assert (retried.status_code, retried.json()["draft_revision"]) == (201, 1)
    agent_id = UUID(retried.json()["agent_id"])
    assert studio.registry.snapshot(agent_id, 1)["instructions"] == DRAFT["instructions"]


async def test_a_definite_refusal_frees_the_key(studio: Studio) -> None:
    draft = await studio.draft()
    studio.registry.failures = [RegistryRejected(403, [])]
    refused = await studio.publish(draft["id"], key="refused-key")
    assert code(refused) == (403, "forbidden")
    again = await studio.publish(draft["id"], key="refused-key")
    assert (again.status_code, again.json()["version"]) == (201, 1)


async def test_an_invalid_draft_never_reaches_the_registry(studio: Studio) -> None:
    response = await studio.client.post(
        "/api/v1/studio/drafts",
        json={**DRAFT, "tools": ["shell.exec"], "model": {"provider": "local", "model": "gpt"}},
        headers=studio.user(),
    )
    published = await studio.publish(response.json()["id"])
    assert code(published) == (422, "validation_failed")
    assert published.json()["error"]["details"] == [
        {"field": "model.model", "issue": "unknown_model"},
        {"field": "tools[0]", "issue": "tool_not_approved"},
    ]
    assert studio.registry.calls == []


async def test_publishing_a_revision_the_caller_did_not_see_is_refused(studio: Studio) -> None:
    draft = await studio.draft()
    await studio.patch(draft["id"], {"instructions": NEW_INSTRUCTIONS}, '"1"')
    stale = await studio.publish(draft["id"], if_match='"1"')
    assert code(stale) == (412, "precondition_failed")
    assert studio.registry.calls == []


async def test_a_key_reused_for_another_operation_conflicts(studio: Studio) -> None:
    draft = await studio.draft()
    await studio.publish(draft["id"], key="shared-key")
    reused = await studio.revert(draft["id"], 1, "shared-key", '"1"')
    assert code(reused) == (409, "conflict")


async def test_revert_publishes_the_old_content_as_a_new_version(studio: Studio) -> None:
    draft = await studio.draft()
    v1 = (await studio.publish(draft["id"], key="p1")).json()
    await studio.patch(draft["id"], {"instructions": NEW_INSTRUCTIONS}, '"1"')
    v2 = (await studio.publish(draft["id"], key="p2")).json()

    reverted = await studio.revert(draft["id"], 1, "r1", '"2"')
    assert reverted.status_code == 201
    assert reverted.headers["etag"] == '"3"'
    body = reverted.json()
    assert (body["version"], body["kind"], body["reverted_from"], body["draft_revision"]) == (
        3,
        "revert",
        1,
        3,
    )
    agent_id = UUID(v1["agent_id"])
    assert studio.registry.snapshot(agent_id, 3) == studio.registry.snapshot(agent_id, 1)
    assert body["digest"] == v1["digest"]
    current = await studio.client.get(f"/api/v1/studio/drafts/{draft['id']}", headers=studio.user())
    assert (
        current.json()["instructions"],
        current.json()["revision"],
        current.json()["latest_version"],
    ) == (DRAFT["instructions"], 3, 3)

    replay = await studio.revert(draft["id"], 1, "r1", '"3"')
    assert (replay.status_code, replay.json()) == (200, body)
    versions = await studio.client.get(
        f"/api/v1/studio/drafts/{draft['id']}/versions", headers=studio.user()
    )
    assert versions.json()["items"] == [body, v2, v1]


async def test_revert_needs_if_match_and_a_published_version(studio: Studio) -> None:
    draft = await studio.draft()
    await studio.publish(draft["id"], key="p1")
    assert code(await studio.revert(draft["id"], 1, "r1", None)) == (428, "precondition_failed")
    assert code(await studio.revert(draft["id"], 9, "r2", '"1"')) == (404, "not_found")
    assert code(await studio.revert(draft["id"], 1, "r3", '"7"')) == (412, "precondition_failed")
    other = await studio.client.post(
        f"/api/v1/studio/drafts/{draft['id']}/revert",
        json={"version": 1},
        headers={**studio.user(tenant=OTHER_TENANT), "Idempotency-Key": "r4", "If-Match": '"1"'},
    )
    assert code(other) == (404, "not_found")
    assert len(studio.registry.bodies) == 1
