"""Ed25519 test tokens shaped like identity's, as packages/auth/tests/conftest.py mints them."""

import time
import uuid
from typing import Any
from uuid import UUID

import jwt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from jwt.algorithms import OKPAlgorithm

KID = "distribution-test-key"


class TokenMinter:
    def __init__(self) -> None:
        self.key = Ed25519PrivateKey.generate()

    def jwks(self) -> dict[str, Any]:
        jwk = OKPAlgorithm.to_jwk(self.key.public_key(), as_dict=True)
        return {"keys": [{**jwk, "kid": KID, "alg": "EdDSA", "use": "sig"}]}

    def _encode(self, claims: dict[str, Any]) -> str:
        now = int(time.time())
        base = {
            "iss": "agentos-identity",
            "aud": "agentos",
            "iat": now,
            "exp": now + 900,
            "jti": str(uuid.uuid4()),
        }
        return jwt.encode({**base, **claims}, self.key, algorithm="EdDSA", headers={"kid": KID})

    def user(self, tenant_id: UUID, role: str = "admin", user_id: UUID | None = None) -> str:
        return self._encode(
            {
                "typ": "access",
                "sub": str(user_id or uuid.uuid4()),
                "tid": str(tenant_id),
                "role": role,
                "op": False,
                "sid": str(uuid.uuid4()),
            }
        )

    def service(self, service_id: str) -> str:
        return self._encode({"typ": "service", "sub": f"service:{service_id}"})

    def subject(self, token: str) -> dict[str, Any]:
        claims: dict[str, Any] = jwt.decode(
            token,
            self.key.public_key(),
            algorithms=["EdDSA"],
            audience="agentos",
            issuer="agentos-identity",
        )
        return claims
