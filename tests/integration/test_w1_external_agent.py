"""Workflow 1: register an external agent, assign an owner, make it discoverable to colleagues."""

from collections.abc import Callable

import pytest

from agentos_tests.gateway import (
    ADA,
    ALAN,
    CORE,
    GRACE,
    MAYA,
    Client,
    error,
    expect,
    tenant_id,
    unique,
    user_id,
)

pytestmark = [
    pytest.mark.requires_stack,
    pytest.mark.requires_modules(*CORE),
    pytest.mark.requires_contracts("identity", "registry"),
]


def external_agent(name: str, visibility: str) -> dict[str, object]:
    return {
        "kind": "external",
        "name": name,
        "description": "Synthetic external agent that triages invoices.",
        "owner_id": user_id(GRACE),
        "team": "finance",
        "tags": ["invoices"],
        "capabilities": ["invoice triage"],
        "protocol": "rest",
        "endpoint_url": "https://agents.example.invalid/invoice-triage",
        "visibility": visibility,
        "lifecycle": "active",
    }


def test_external_agent_is_owned_and_discoverable_by_colleagues_only(
    sign_in: Callable[[str], Client],
) -> None:
    ada, alan, maya = sign_in(ADA), sign_in(ALAN), sign_in(MAYA)
    name = unique("Invoice triage")
    agent = expect(ada.call("registry", "registerAgent", json=external_agent(name, "tenant")), 201)
    assert {
        key: agent[key] for key in ("kind", "owner_id", "tenant_id", "visibility", "lifecycle")
    } == {
        "kind": "external",
        "owner_id": user_id(GRACE),
        "tenant_id": tenant_id("northwind"),
        "visibility": "tenant",
        "lifecycle": "active",
    }
    assert agent["execution"] == {"mode": "external", "endpoint_verified": False}
    assert agent["provenance"]["source"] == "manual"

    found = expect(alan.call("registry", "listAgents", params={"q": name}), 200)
    assert [item["id"] for item in found["items"]] == [agent["id"]]
    assert expect(maya.call("registry", "listAgents", params={"q": name}), 200)["items"] == []
    assert error(maya.call("registry", "getAgent", path={"agent_id": agent["id"]})) == (
        404,
        "not_found",
    )


def test_private_agent_becomes_visible_through_a_grant(sign_in: Callable[[str], Client]) -> None:
    ada, alan = sign_in(ADA), sign_in(ALAN)
    name = unique("Contract review")
    agent = expect(
        ada.call("registry", "registerAgent", json=external_agent(name, "restricted")), 201
    )
    assert expect(alan.call("registry", "listAgents", params={"q": name}), 200)["items"] == []
    assert error(alan.call("registry", "getAgent", path={"agent_id": agent["id"]})) == (
        404,
        "not_found",
    )

    grant = expect(
        ada.call(
            "registry",
            "putGrant",
            path={"agent_id": agent["id"], "user_id": user_id(ALAN)},
            json={"permission": "use"},
        ),
        200,
    )
    assert (grant["permission"], grant["granted_by"]) == ("use", user_id(ADA))
    assert (
        expect(alan.call("registry", "getAgent", path={"agent_id": agent["id"]}), 200)["name"]
        == name
    )


def test_viewer_cannot_register_agents(sign_in: Callable[[str], Client]) -> None:
    alan = sign_in(ALAN)
    response = alan.call(
        "registry", "registerAgent", json=external_agent(unique("Denied"), "tenant")
    )
    assert error(response) == (403, "forbidden")
