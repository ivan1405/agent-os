import json
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from jwt.algorithms import OKPAlgorithm

from agentos_api_gateway.catalog import Catalog

KID = "gateway-test-key"
FIXTURES = Path(__file__).parent / "fixtures"
REPO = Path(__file__).resolve().parents[2]
NORTHWIND = "0b7d1c3e-5a40-4c5e-9a43-1f0a7c2e9b01"
CONTOSO = "6f2e8a91-3c4b-4d7e-8f10-2a9b5c6d7e02"
GRACE = "a1000000-0000-4000-8000-000000000002"
MAYA = "b2000000-0000-4000-8000-000000000001"
OPERATOR = "c3000000-0000-4000-8000-000000000001"

Mint = Callable[..., str]


@pytest.fixture(scope="session")
def signing_key() -> Ed25519PrivateKey:
    return Ed25519PrivateKey.generate()


@pytest.fixture(scope="session")
def jwks(signing_key: Ed25519PrivateKey) -> dict[str, Any]:
    jwk = OKPAlgorithm.to_jwk(signing_key.public_key(), as_dict=True)
    return {"keys": [{**jwk, "kid": KID, "alg": "EdDSA", "use": "sig"}]}


@pytest.fixture(scope="session")
def mint(signing_key: Ed25519PrivateKey) -> Mint:
    """Grace, builder in Northwind, unless overridden; `service="x"` mints a service token."""

    def _mint(service: str | None = None, **overrides: Any) -> str:
        now = int(time.time())
        claims: dict[str, Any] = {
            "iss": "agentos-identity",
            "aud": "agentos",
            "typ": "access",
            "sub": GRACE,
            "tid": NORTHWIND,
            "role": "builder",
            "op": False,
            "sid": str(uuid.uuid4()),
            "iat": now,
            "exp": now + 900,
            "jti": str(uuid.uuid4()),
        }
        if service is not None:
            claims = {**claims, "typ": "service", "sub": f"service:{service}"}
            for name in ("tid", "role", "op", "sid"):
                claims.pop(name)
        claims.update(overrides)
        return jwt.encode(claims, signing_key, algorithm="EdDSA", headers={"kid": KID})

    return _mint


@pytest.fixture
def catalog() -> Catalog:
    return Catalog.load(FIXTURES / "catalog.json")


def catalog_document() -> dict[str, Any]:
    document: dict[str, Any] = json.loads((FIXTURES / "catalog.json").read_text())
    return document
