import time
import uuid
from collections.abc import Callable
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from jwt.algorithms import OKPAlgorithm

KID = "marketplace-test-key"
NORTHWIND = uuid.UUID("0b7d1c3e-5a40-4c5e-9a43-1f0a7c2e9b01")
CONTOSO = uuid.UUID("6f2e8a91-3c4b-4d7e-8f10-2a9b5c6d7e02")
ADA = uuid.UUID("a1000000-0000-4000-8000-000000000001")  # northwind admin
GRACE = uuid.UUID("a1000000-0000-4000-8000-000000000002")  # northwind builder
ALAN = uuid.UUID("a1000000-0000-4000-8000-000000000003")  # northwind viewer
MAYA = uuid.UUID("b2000000-0000-4000-8000-000000000001")  # contoso admin
OMAR = uuid.UUID("b2000000-0000-4000-8000-000000000002")  # contoso builder
LINUS = uuid.UUID("c3000000-0000-4000-8000-000000000001")  # northwind builder, contoso viewer


@pytest.fixture(scope="session")
def signing_key() -> Ed25519PrivateKey:
    return Ed25519PrivateKey.generate()


@pytest.fixture(scope="session")
def jwks(signing_key: Ed25519PrivateKey) -> dict[str, Any]:
    jwk = OKPAlgorithm.to_jwk(signing_key.public_key(), as_dict=True)
    return {"keys": [{**jwk, "kid": KID, "alg": "EdDSA", "use": "sig"}]}


def _encode(key: Ed25519PrivateKey, claims: dict[str, Any]) -> str:
    now = int(time.time())
    base = {"iss": "agentos-identity", "aud": "agentos", "iat": now, "exp": now + 900}
    return jwt.encode(
        {**base, "jti": str(uuid.uuid4()), **claims}, key, algorithm="EdDSA", headers={"kid": KID}
    )


@pytest.fixture(scope="session")
def user_token(signing_key: Ed25519PrivateKey) -> Callable[[uuid.UUID, uuid.UUID, str], str]:
    def mint(user_id: uuid.UUID, tenant_id: uuid.UUID, role: str) -> str:
        return _encode(
            signing_key,
            {
                "typ": "access",
                "sub": str(user_id),
                "tid": str(tenant_id),
                "role": role,
                "op": False,
                "sid": str(uuid.uuid4()),
            },
        )

    return mint


@pytest.fixture(scope="session")
def service_token(signing_key: Ed25519PrivateKey) -> Callable[[str], str]:
    def mint(service_id: str) -> str:
        return _encode(signing_key, {"typ": "service", "sub": f"service:{service_id}"})

    return mint


FABRIKAM = uuid.UUID("9d3c4b5a-6e7f-4a8b-9c0d-1e2f3a4b5c03")  # no marketplace licence
PAT = uuid.UUID("d4000000-0000-4000-8000-000000000001")  # fabrikam admin
