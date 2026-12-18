import time
import uuid
from collections.abc import Callable
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from jwt.algorithms import OKPAlgorithm

KID = "test-key-1"


@pytest.fixture
def signing_key() -> Ed25519PrivateKey:
    return Ed25519PrivateKey.generate()


@pytest.fixture
def jwks(signing_key: Ed25519PrivateKey) -> dict[str, Any]:
    jwk = OKPAlgorithm.to_jwk(signing_key.public_key(), as_dict=True)
    return {"keys": [{**jwk, "kid": KID, "alg": "EdDSA", "use": "sig"}]}


@pytest.fixture
def mint(signing_key: Ed25519PrivateKey) -> Callable[..., str]:
    def _mint(key: Ed25519PrivateKey | None = None, kid: str = KID, **overrides: Any) -> str:
        now = int(time.time())
        claims: dict[str, Any] = {
            "iss": "agentos-identity",
            "aud": "agentos",
            "typ": "access",
            "sub": "a1000000-0000-4000-8000-000000000002",
            "tid": "0b7d1c3e-5a40-4c5e-9a43-1f0a7c2e9b01",
            "role": "builder",
            "op": False,
            "sid": str(uuid.uuid4()),
            "iat": now,
            "exp": now + 900,
            "jti": str(uuid.uuid4()),
        }
        claims.update(overrides)
        claims = {k: v for k, v in claims.items() if v is not ...}
        return jwt.encode(claims, key or signing_key, algorithm="EdDSA", headers={"kid": kid})

    return _mint
