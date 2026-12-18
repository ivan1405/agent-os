"""Gateway boundary and licensing rules that every journey relies on (brief section 9)."""

from collections.abc import Callable, Iterator

import httpx
import pytest

from agentos_tests.compose import ComposeProject
from agentos_tests.gateway import (
    ADA,
    CORE,
    GRACE,
    MAYA,
    OPERATOR,
    Client,
    error,
    expect,
    issues,
    tenant_id,
    unique,
)
from agentos_tests.journeys import (
    approvals_required,
    licensed_modules,
    policy_in_force,
    publish_native,
)

pytestmark = pytest.mark.requires_stack
core = [pytest.mark.requires_modules(*CORE), pytest.mark.requires_contracts("identity", "registry")]


@pytest.fixture
def execution_licensed(sign_in: Callable[[str], Client]) -> Iterator[None]:
    with licensed_modules(
        sign_in(OPERATOR), "northwind", "studio", "runtime", "model-gateway", "governance"
    ):
        yield


def apply(
    marks: list[pytest.MarkDecorator],
) -> Callable[[Callable[..., None]], Callable[..., None]]:
    def decorate(test: Callable[..., None]) -> Callable[..., None]:
        for mark in marks:
            test = mark(test)
        return test

    return decorate


@apply(core)
def test_requests_without_a_session_are_unauthenticated(gateway_url: str) -> None:
    response = httpx.get(f"{gateway_url}/api/v1/registry/agents", timeout=10)
    assert error(response) == (401, "unauthenticated")


@apply(core)
def test_internal_routes_are_not_exposed_by_the_gateway(sign_in: Callable[[str], Client]) -> None:
    assert sign_in(ADA).get("/internal/v1/catalog/agents").status_code == 404


@apply(core)
def test_spoofed_tenant_headers_are_ignored(sign_in: Callable[[str], Client]) -> None:
    ada, maya = sign_in(ADA), sign_in(MAYA)
    name = unique("Contoso only")
    body = {
        "kind": "external",
        "name": name,
        "description": "Synthetic.",
        "visibility": "tenant",
        "lifecycle": "active",
    }
    expect(maya.call("registry", "registerAgent", json=body), 201)
    spoofed = {"X-Tenant-Id": tenant_id("contoso"), "X-Role": "admin", "X-Principal-Id": "spoof"}
    response = ada.http.get("/api/v1/registry/agents", params={"q": name}, headers=spoofed)
    assert expect(response, 200)["items"] == []


@apply(core)
def test_core_modules_are_available_and_licensed_for_every_tenant(
    sign_in: Callable[[str], Client],
) -> None:
    for user in (sign_in(ADA), sign_in(MAYA)):
        modules = expect(user.get("/api/v1/me/capabilities"), 200)["modules"]
        assert sorted(
            (m["id"], m["available"], m["licensed"]) for m in modules if m["kind"] == "core"
        ) == [
            ("api-gateway", True, True),
            ("identity", True, True),
            ("licensing", True, True),
            ("registry", True, True),
        ]


@pytest.mark.requires_modules(*CORE, "studio", "runtime", "governance")
@pytest.mark.requires_contracts("identity", "studio", "runtime", "governance")
def test_a_required_policy_service_outage_denies_execution(
    sign_in: Callable[[str], Client], own_stack: ComposeProject, execution_licensed: None
) -> None:
    ada, grace = sign_in(ADA), sign_in(GRACE)
    agent = publish_native(grace, unique("Outage probe"), "Answer briefly.")
    policy = {
        "name": unique("Execution needs approval"),
        "action": "agent.execute",
        "scope": "*",
        "enabled": True,
    }
    with policy_in_force(ada, policy):
        run = {
            "agent_id": agent["agent_id"],
            "agent_version": agent["version"],
            "input": {"text": "hello"},
        }

        with approvals_required(ada, "agent.execute"):
            unapproved = grace.call("runtime", "createRun", json=run)
            assert (error(unapproved), issues(unapproved)) == (
                (403, "forbidden"),
                ["approval_required", "approval_missing"],
            )
            own_stack.run("stop", "governance")
            try:
                assert error(grace.call("runtime", "createRun", json=run)) == (
                    503,
                    "dependency_unavailable",
                )
            finally:
                own_stack.up(services=["governance"], build=False, no_deps=True)
