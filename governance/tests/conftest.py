import json
import time
import uuid
from collections.abc import Callable
from typing import Any
from uuid import UUID

import httpx
import jwt
import pytest
from agentos_auth import (
    Auth,
    EntitlementClient,
    ModuleManifest,
    ServiceTokenProvider,
    TokenVerifier,
)
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from jwt.algorithms import OKPAlgorithm
from sqlalchemy.ext.asyncio import AsyncEngine

from agentos_governance.adapters.cursor import CursorCodec
from agentos_governance.adapters.requirements import EntitlementGovernanceLicense
from agentos_governance.application.ports import PortUnavailableError
from agentos_governance.application.service import GovernanceService
from agentos_governance.domain.model import GovernedAction
from agentos_governance.main import Container, manifest_path

KID = "test-key-1"
NORTHWIND = UUID("0b7d1c3e-5a40-4c5e-9a43-1f0a7c2e9b01")
CONTOSO = UUID("6f2e8a91-3c4b-4d7e-8f10-2a9b5c6d7e02")
ADA = UUID("a1000000-0000-4000-8000-000000000001")  # Northwind admin
GRACE = UUID("a1000000-0000-4000-8000-000000000002")  # Northwind builder
ALAN = UUID("a1000000-0000-4000-8000-000000000003")  # Northwind viewer
MAYA = UUID("b2000000-0000-4000-8000-000000000001")  # Contoso admin
OMAR = UUID("b2000000-0000-4000-8000-000000000002")  # Contoso builder


class FakePlatform:
    """Identity (JWKS, service tokens) and licensing behind one httpx MockTransport."""

    def __init__(self, key: Ed25519PrivateKey) -> None:
        self.key = key
        self.licenses: dict[tuple[UUID, str], str] = {}
        self.licensing_down = False
        self.licensing_calls = 0

    def mint(self, **claims: Any) -> str:
        now = int(time.time())
        payload: dict[str, Any] = {
            "iss": "agentos-identity",
            "aud": "agentos",
            "typ": "access",
            "op": False,
            "sid": str(uuid.uuid4()),
            "iat": now,
            "exp": now + 900,
            "jti": str(uuid.uuid4()),
        }
        payload.update(claims)
        return jwt.encode(payload, self.key, algorithm="EdDSA", headers={"kid": KID})

    def user(self, user_id: UUID, tenant_id: UUID, role: str) -> dict[str, str]:
        token = self.mint(sub=str(user_id), tid=str(tenant_id), role=role)
        return {"Authorization": f"Bearer {token}"}

    def service(self, service_id: str) -> dict[str, str]:
        token = self.mint(typ="service", sub=f"service:{service_id}")
        return {"Authorization": f"Bearer {token}"}

    def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.url.host == "identity":
            if path == "/internal/v1/jwks":
                jwk = OKPAlgorithm.to_jwk(self.key.public_key(), as_dict=True)
                return httpx.Response(
                    200, json={"keys": [{**jwk, "kid": KID, "alg": "EdDSA", "use": "sig"}]}
                )
            if path == "/internal/v1/service-tokens":
                service_id = json.loads(request.content)["service_id"]
                token = self.mint(typ="service", sub=f"service:{service_id}")
                return httpx.Response(200, json={"access_token": token, "expires_in": 900})
        if request.url.host == "licensing" and path.startswith("/internal/v1/entitlements/"):
            self.licensing_calls += 1
            if self.licensing_down:
                raise httpx.ConnectError("licensing is down", request=request)
            tenant, entitlement = path.rsplit("/", 2)[-2:]
            status = self.licenses.get((UUID(tenant), entitlement), "active")
            return httpx.Response(200, json={"status": status})
        return httpx.Response(404)


class FakeRequirements:
    """Stands in for the proposed Core setting: which governed actions need approval per tenant."""

    source = "static"

    def __init__(self) -> None:
        self.required: dict[UUID, frozenset[GovernedAction]] = {}
        self.down = False

    async def required_actions(self, tenant_id: UUID) -> frozenset[GovernedAction]:
        if self.down:
            raise PortUnavailableError("identity")
        return self.required.get(tenant_id, frozenset())


def build_test_container(
    engine: AsyncEngine, platform: FakePlatform, requirements: FakeRequirements
) -> Container:
    http = httpx.AsyncClient(transport=httpx.MockTransport(platform.handle))
    tokens = ServiceTokenProvider("http://identity", "governance", "test-secret", http)
    entitlements = EntitlementClient("http://licensing", tokens, http)
    service = GovernanceService(
        engine,
        requirements,
        EntitlementGovernanceLicense(entitlements),
        CursorCodec(b"test-cursor-key-0123456789abcdef"),
    )
    verifier = TokenVerifier("http://identity/internal/v1/jwks", http)
    auth = Auth(verifier, ModuleManifest.load(manifest_path()), entitlements)
    return Container(engine, auth, service, [http.aclose])


@pytest.fixture
def platform() -> FakePlatform:
    return FakePlatform(Ed25519PrivateKey.generate())


@pytest.fixture
def requirements() -> FakeRequirements:
    fake = FakeRequirements()
    fake.required[NORTHWIND] = frozenset({GovernedAction.DISTRIBUTE})
    return fake


Headers = Callable[..., dict[str, str]]
