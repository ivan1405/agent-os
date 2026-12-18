"""Workstream B acceptance over HTTP against the assembled Compose stack (see run.sh).

python acceptance.py seed     registry only: workflow 1 and tenant isolation
python acceptance.py verify   after marketplace started late: sync, listing, isolation, withdrawal
"""

import os
import sys
import time
from collections.abc import Callable
from typing import Any

import httpx

NORTHWIND = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a01"
CONTOSO = "7a2b3c4d-5e6f-4a70-8b9c-0d1e2f3a4b02"
GRACE = "b1000000-0000-4000-8000-000000000001"  # northwind builder
ALAN = "b1000000-0000-4000-8000-000000000002"  # northwind viewer
OMAR = "c2000000-0000-4000-8000-000000000001"  # contoso builder
RUN = os.environ.get("E2E_RUN", "local")
NAME = f"Supplier Lookup {RUN}"
LATE = f"Contract Checker {RUN}"
REGISTRY = "http://registry:8000/api/v1/registry"
MARKETPLACE = "http://marketplace:8000/api/v1/marketplace"
http = httpx.Client(timeout=10)


def user(user_id: str, tenant_id: str, role: str) -> dict[str, str]:
    body = {"user_id": user_id, "tenant_id": tenant_id, "role": role}
    token = http.post("http://identity:8000/test/v1/user-tokens", json=body).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def service(service_id: str) -> dict[str, str]:
    body = {"service_id": service_id, "secret": "e2e"}
    token = http.post("http://identity:8000/internal/v1/service-tokens", json=body).json()
    return {"Authorization": f"Bearer {token['access_token']}"}


def expect(response: httpx.Response, status: int) -> Any:
    assert response.status_code == status, (
        f"{response.request.url}: {response.status_code} {response.text}"
    )
    return response.json()


def eventually(fetch: Callable[[], Any], done: Callable[[Any], bool], seconds: float = 30) -> Any:
    deadline = time.monotonic() + seconds
    while True:
        value = fetch()
        if done(value) or time.monotonic() > deadline:
            assert done(value), value
            return value
        time.sleep(0.5)


def find(headers: dict[str, str], name: str) -> list[dict[str, Any]]:
    page = expect(http.get(f"{REGISTRY}/agents", params={"q": name}, headers=headers), 200)
    return [item for item in page["items"] if item["name"] == name]


def check(step: str) -> None:
    print(f"PASS {step}", flush=True)


def seed() -> None:
    grace, alan, omar = (
        user(GRACE, NORTHWIND, "builder"),
        user(ALAN, NORTHWIND, "viewer"),
        user(OMAR, CONTOSO, "builder"),
    )
    external = {
        "kind": "external",
        "name": NAME,
        "description": "Finds supplier records by synthetic tax id.",
        "team": "Finance",
        "tags": ["finance"],
        "capabilities": ["Supplier lookup"],
        "provider": "Example Partner",
        "protocol": "a2a",
        "endpoint_url": "https://agents.example.com/a2a",
        "visibility": "tenant",
    }
    agent = expect(http.post(f"{REGISTRY}/agents", json=external, headers=grace), 201)
    for label in ("1.0.0", "1.1.0"):
        body = {"external_version": label, "tools": ["supplier.lookup"]}
        expect(
            http.post(f"{REGISTRY}/agents/{agent['id']}/versions", json=body, headers=grace), 201
        )
    assert [item["id"] for item in find(alan, NAME)] == [agent["id"]]
    decision = expect(
        http.post(
            "http://registry:8000/internal/v1/access-checks",
            json={
                "tenant_id": NORTHWIND,
                "principal": {"user_id": ALAN, "role": "viewer"},
                "action": "launch",
                "agent_id": agent["id"],
                "version": None,
            },
            headers=service("runtime"),
        ),
        200,
    )
    assert (decision["decision"], decision["version"]) == ("allow", 2), decision
    check("workflow 1: manual external registration, two versions, viewer can launch v2")

    expect(http.get(f"{REGISTRY}/agents/{agent['id']}", headers=omar), 404)
    expect(http.get(f"{REGISTRY}/agents/{agent['id']}/versions/1", headers=omar), 404)
    assert find(omar, NAME) == []
    check("tenant isolation in registry: contoso gets 404 for northwind ids and cannot search them")


def verify() -> None:
    grace, alan, omar = (
        user(GRACE, NORTHWIND, "builder"),
        user(ALAN, NORTHWIND, "viewer"),
        user(OMAR, CONTOSO, "builder"),
    )
    agent_id = find(grace, NAME)[0]["id"]

    def listable() -> list[dict[str, Any]]:
        page = expect(http.get(f"{MARKETPLACE}/agents", params={"q": NAME}, headers=grace), 200)
        return [item for item in page["items"] if item["id"] == agent_id]

    synced = eventually(listable, lambda items: len(items) == 1)
    assert synced[0]["latest_version"] == 2, synced
    check("late marketplace: initial sync shows the agent registered before marketplace started")

    body = {"agent_id": agent_id, "category": "finance", "version": 2}
    listing = expect(http.post(f"{MARKETPLACE}/listings", json=body, headers=grace), 201)
    found = expect(
        http.get(f"{MARKETPLACE}/listings", params={"q": "supplier lookup"}, headers=alan), 200
    )
    assert listing["id"] in [item["id"] for item in found["items"]]
    handoff = expect(http.post(f"{MARKETPLACE}/listings/{listing['id']}/launch", headers=alan), 200)
    assert (handoff["version"], handoff["target"]["mode"]) == (2, "external"), handoff
    check("listing published, found by name and launched (hand-off to external endpoint, v2)")

    expect(http.get(f"{MARKETPLACE}/listings/{listing['id']}", headers=omar), 404)
    expect(http.post(f"{MARKETPLACE}/listings/{listing['id']}/launch", headers=omar), 404)
    others = expect(
        http.get(f"{MARKETPLACE}/listings", params={"q": "supplier lookup"}, headers=omar), 200
    )
    assert listing["id"] not in [item["id"] for item in others["items"]]
    check("tenant isolation in marketplace: contoso gets 404 for the northwind listing")

    reason = {"reason": "Synthetic regression"}
    expect(
        http.post(f"{REGISTRY}/agents/{agent_id}/versions/2/withdraw", json=reason, headers=grace),
        200,
    )
    denied = expect(http.post(f"{MARKETPLACE}/listings/{listing['id']}/launch", headers=alan), 409)
    assert denied["error"]["details"] == [{"field": "version", "issue": "version_withdrawn"}], (
        denied
    )
    check("withdrawn version: launch of the pinned listing is denied (409 version_withdrawn)")

    late = {
        "kind": "external",
        "name": LATE,
        "description": "Checks synthetic contracts.",
        "team": "Legal",
        "tags": [],
        "capabilities": ["Contract check"],
        "provider": "Example Partner",
        "protocol": "a2a",
        "endpoint_url": "https://agents.example.com/contracts",
        "visibility": "tenant",
    }
    created = expect(http.post(f"{REGISTRY}/agents", json=late, headers=grace), 201)
    expect(
        http.post(
            f"{REGISTRY}/agents/{created['id']}/versions",
            json={"external_version": "1.0.0"},
            headers=grace,
        ),
        201,
    )
    eventually(
        lambda: expect(http.get(f"{MARKETPLACE}/agents", params={"q": LATE}, headers=grace), 200)[
            "items"
        ],
        lambda items: (
            [item["latest_version"] for item in items if item["id"] == created["id"]] == [1]
        ),
    )
    check("events: an agent registered after marketplace started reaches it through NATS")


if __name__ == "__main__":
    {"seed": seed, "verify": verify}[sys.argv[1]]()
