from datetime import UTC, datetime
from uuid import UUID

import httpx
from agentos_auth import Principal, ServiceTokenProvider

from agentos_api_gateway.capabilities import (
    CapabilitiesService,
    LicensingClient,
    ReadinessProbe,
)
from agentos_api_gateway.catalog import Catalog, Module
from tests.conftest import GRACE, NORTHWIND, OPERATOR

NOW = datetime(2026, 12, 18, 19, 30, tzinfo=UTC)
GRACE_PRINCIPAL = Principal(subject=GRACE, kind="user", tenant_id=UUID(NORTHWIND), role="builder")


class FakeReadiness:
    def __init__(self, down: set[str]) -> None:
        self.down = down

    async def ready(self, module: Module) -> bool:
        return module.id not in self.down


class FakeLicenses:
    def __init__(self, statuses: dict[str, str] | None) -> None:
        self.statuses_by_entitlement = statuses
        self.calls: list[UUID] = []

    async def statuses(self, tenant_id: UUID) -> dict[str, str] | None:
        self.calls.append(tenant_id)
        return self.statuses_by_entitlement


def module(
    id: str, available: bool, licensed: bool, actions: list[str], reason: str, kind: str
) -> dict[str, object]:
    return {
        "id": id,
        "kind": kind,
        "available": available,
        "licensed": licensed,
        "actions": actions,
        "reason": reason,
    }


async def test_builder_sees_each_reason(catalog: Catalog) -> None:
    licenses = FakeLicenses(
        {"finops": "active", "evaluations": "suspended", "distribution": "active"}
    )
    service = CapabilitiesService(catalog, FakeReadiness({"distribution"}), licenses, lambda: NOW)

    result = await service.for_principal(GRACE_PRINCIPAL)

    assert licenses.calls == [UUID(NORTHWIND)]
    assert result.model_dump(mode="json") == {
        "tenant_id": NORTHWIND,
        "principal": {"user_id": GRACE, "role": "builder", "platform_operator": False},
        "generated_at": "2026-12-18T19:30:00Z",
        "partial": False,
        "modules": [
            module("api-gateway", True, True, [], "available", "core"),
            module("distribution", False, True, [], "unavailable", "optional"),
            module(
                "evaluations", True, False, ["evaluations.history.read"], "unlicensed", "optional"
            ),
            module("finops", True, True, ["finops.costs.read"], "available", "optional"),
            module("identity", True, True, [], "forbidden", "core"),
            module("licensing", True, True, [], "forbidden", "core"),
            module(
                "registry",
                True,
                True,
                ["registry.agent.read", "registry.agent.write"],
                "available",
                "core",
            ),
        ],
    }


async def test_licensing_outage_reports_licensed_modules_as_unlicensed(catalog: Catalog) -> None:
    service = CapabilitiesService(catalog, FakeReadiness(set()), FakeLicenses(None), lambda: NOW)

    result = await service.for_principal(GRACE_PRINCIPAL)

    assert result.partial is True
    assert [(m.id, m.licensed, m.actions, m.reason) for m in result.modules] == [
        ("api-gateway", True, [], "available"),
        ("distribution", False, [], "unlicensed"),
        ("evaluations", False, ["evaluations.history.read"], "unlicensed"),
        ("finops", False, [], "unlicensed"),
        ("identity", True, [], "forbidden"),
        ("licensing", True, [], "forbidden"),
        ("registry", True, ["registry.agent.read", "registry.agent.write"], "available"),
    ]


async def test_operator_without_tenant_gets_operator_actions_only(catalog: Catalog) -> None:
    licenses = FakeLicenses({"finops": "active"})
    service = CapabilitiesService(catalog, FakeReadiness(set()), licenses, lambda: NOW)
    operator = Principal(subject=OPERATOR, kind="user", platform_operator=True)

    result = await service.for_principal(operator)

    assert licenses.calls == []
    assert (result.tenant_id, result.partial) == (None, False)
    assert [(m.id, m.licensed, m.actions, m.reason) for m in result.modules] == [
        ("api-gateway", True, [], "available"),
        ("distribution", False, [], "unlicensed"),
        ("evaluations", False, [], "unlicensed"),
        ("finops", False, [], "unlicensed"),
        ("identity", True, [], "forbidden"),
        ("licensing", True, ["licensing.grants.manage"], "available"),
        ("registry", True, [], "forbidden"),
    ]


async def test_readiness_is_cached_for_the_ttl_then_rechecked(catalog: Catalog) -> None:
    answers = iter([503, 200])
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(next(answers))

    now = [100.0]
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        probe = ReadinessProbe(http, ttl_seconds=5, clock=lambda: now[0])
        registry = catalog.module("registry")
        assert registry is not None
        first = await probe.ready(registry)
        now[0] = 104.9
        cached = await probe.ready(registry)
        now[0] = 105.0
        rechecked = await probe.ready(registry)

    assert (first, cached, rechecked) == (False, False, True)
    assert calls == ["http://registry:8000/health/ready"] * 2


async def test_licensing_client_uses_a_service_token_and_fails_closed() -> None:
    seen: list[tuple[str, str | None]] = []
    failing = [False]

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.path, request.headers.get("authorization")))
        if request.url.path == "/internal/v1/service-tokens":
            return httpx.Response(200, json={"access_token": "svc-token", "expires_in": 300})
        if failing[0]:
            return httpx.Response(503, json={"error": {"code": "internal_error"}})
        return httpx.Response(
            200,
            json={
                "tenant_id": NORTHWIND,
                "entitlements": {
                    "finops": {"status": "active", "valid_until": None, "limits": {}},
                    "evaluations": {"status": "revoked", "valid_until": None, "limits": {}},
                },
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        tokens = ServiceTokenProvider("http://identity:8000", "api-gateway", "s", http)
        client = LicensingClient("http://licensing:8000", tokens, http)
        answered = await client.statuses(UUID(NORTHWIND))
        failing[0] = True
        failed = await client.statuses(UUID(NORTHWIND))

    assert answered == {"finops": "active", "evaluations": "revoked"}
    assert failed is None
    assert seen == [
        ("/internal/v1/service-tokens", None),
        (f"/internal/v1/entitlements/{NORTHWIND}", "Bearer svc-token"),
        (f"/internal/v1/entitlements/{NORTHWIND}", "Bearer svc-token"),
    ]
