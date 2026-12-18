import json
import time
import uuid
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

from agentos_evaluations.adapters.cursor import CursorCodec
from agentos_evaluations.adapters.runtime import EntitlementExecutionLicense
from agentos_evaluations.application.ports import ExecutionFailedError, PortUnavailableError
from agentos_evaluations.application.service import EvaluationsService
from agentos_evaluations.main import Container, manifest_path

KID = "test-key-1"
NORTHWIND = UUID("0b7d1c3e-5a40-4c5e-9a43-1f0a7c2e9b01")
CONTOSO = UUID("6f2e8a91-3c4b-4d7e-8f10-2a9b5c6d7e02")
ADA = UUID("a1000000-0000-4000-8000-000000000001")  # Northwind admin
GRACE = UUID("a1000000-0000-4000-8000-000000000002")  # Northwind builder
ALAN = UUID("a1000000-0000-4000-8000-000000000003")  # Northwind viewer
MAYA = UUID("b2000000-0000-4000-8000-000000000001")  # Contoso admin


class FakePlatform:
    """Identity (JWKS, service tokens) and licensing behind one httpx MockTransport."""

    def __init__(self, key: Ed25519PrivateKey) -> None:
        self.key = key
        self.licenses: dict[tuple[UUID, str], str] = {}
        self.licensing_down = False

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
            if self.licensing_down:
                raise httpx.ConnectError("licensing is down", request=request)
            tenant, entitlement = path.rsplit("/", 2)[-2:]
            status = self.licenses.get((UUID(tenant), entitlement), "active")
            return httpx.Response(200, json={"status": status})
        return httpx.Response(404)


class FakeRunner:
    """Stands in for runtime: answers per case input, or fails like runtime would."""

    def __init__(self) -> None:
        self.answers: dict[str, Any] = {}
        self.down = False
        self.calls: list[tuple[UUID, UUID, int]] = []

    async def execute(
        self, tenant_id: UUID, agent_id: UUID, agent_version: int, case_input: Any
    ) -> Any:
        self.calls.append((tenant_id, agent_id, agent_version))
        if self.down:
            raise PortUnavailableError("runtime")
        key = json.dumps(case_input, sort_keys=True)
        if key not in self.answers:
            raise ExecutionFailedError("500")
        return self.answers[key]


def build_test_container(
    engine: AsyncEngine, platform: FakePlatform, runner: FakeRunner | None
) -> Container:
    http = httpx.AsyncClient(transport=httpx.MockTransport(platform.handle))
    tokens = ServiceTokenProvider("http://identity", "evaluations", "test-secret", http)
    entitlements = EntitlementClient("http://licensing", tokens, http)
    service = EvaluationsService(
        engine,
        CursorCodec(b"test-cursor-key-0123456789abcdef"),
        EntitlementExecutionLicense(entitlements),
        runner,
    )
    verifier = TokenVerifier("http://identity/internal/v1/jwks", http)
    auth = Auth(verifier, ModuleManifest.load(manifest_path()), entitlements)
    return Container(engine, auth, service, [http.aclose])


@pytest.fixture
def platform() -> FakePlatform:
    return FakePlatform(Ed25519PrivateKey.generate())


@pytest.fixture
def runner() -> FakeRunner:
    return FakeRunner()
