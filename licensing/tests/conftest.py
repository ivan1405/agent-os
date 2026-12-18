import time
import uuid
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from jwt.algorithms import OKPAlgorithm

MODULE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = MODULE_ROOT.parent
MANIFEST = MODULE_ROOT / "module.yaml"
CATALOG = MODULE_ROOT / "tests/fixtures/catalog.json"
EVENTS = REPO_ROOT / "contracts/events"

TENANT_A = UUID("0b7d1c3e-5a40-4c5e-9a43-1f0a7c2e9b01")
TENANT_B = UUID("6f2e8a91-3c4b-4d7e-8f10-2a9b5c6d7e02")
ADMIN_A = "a1000000-0000-4000-8000-000000000001"
VIEWER_A = "a1000000-0000-4000-8000-000000000003"
ADMIN_B = "a1000000-0000-4000-8000-000000000004"
OPERATOR = "a1000000-0000-4000-8000-0000000000ff"
KID = "licensing-test-key"


class Tokens:
    """Mints identity-shaped tokens (contracts/auth/claims.schema.json) with a test key."""

    def __init__(self) -> None:
        self.key = Ed25519PrivateKey.generate()

    def jwks(self) -> dict[str, Any]:
        jwk = OKPAlgorithm.to_jwk(self.key.public_key(), as_dict=True)
        return {"keys": [{**jwk, "kid": KID, "alg": "EdDSA", "use": "sig"}]}

    def http(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            transport=httpx.MockTransport(lambda _: httpx.Response(200, json=self.jwks()))
        )

    def _sign(self, claims: dict[str, Any]) -> str:
        now = int(time.time())
        base = {"iss": "agentos-identity", "aud": "agentos", "iat": now, "exp": now + 300}
        base["jti"] = str(uuid.uuid4())
        return jwt.encode({**base, **claims}, self.key, algorithm="EdDSA", headers={"kid": KID})

    def user(
        self,
        subject: str = ADMIN_A,
        tenant: UUID | None = TENANT_A,
        role: str | None = "admin",
        operator: bool = False,
    ) -> str:
        return self._sign(
            {
                "typ": "access",
                "sub": subject,
                "tid": str(tenant) if tenant else None,
                "role": role,
                "op": operator,
                "sid": str(uuid.uuid4()),
            }
        )

    def operator(self) -> str:
        return self.user(OPERATOR, tenant=None, role=None, operator=True)

    def service(self, service_id: str = "finops") -> str:
        return self._sign({"typ": "service", "sub": f"service:{service_id}"})


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def tokens() -> Tokens:
    return Tokens()


@pytest.fixture
def secrets_dir(tmp_path: Path) -> Path:
    directory = tmp_path / "secrets"
    directory.mkdir()
    (directory / "service_secret").write_text("licensing-test-service-secret")
    (directory / "broker_password").write_text("licensing-test-broker-password")
    return directory
