"""Test-only stand-ins for identity and licensing in the e2e stack. Not for any real deployment.

identity: JWKS, service tokens (any configured service id with a non-empty secret), the Core
approval setting (no tenant requires approval) and `POST /test/v1/user-tokens` for synthetic users.
licensing: `marketplace` is active for Northwind and Contoso only.
"""

import sys
import time
import uuid
from typing import Any

import jwt
import uvicorn
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import FastAPI, Header, HTTPException
from jwt.algorithms import OKPAlgorithm

KID = "e2e-1"
NORTHWIND = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a01"
CONTOSO = "7a2b3c4d-5e6f-4a70-8b9c-0d1e2f3a4b02"
SERVICES = {"registry", "marketplace", "runtime", "studio", "distribution", "evaluations"}


def identity() -> FastAPI:
    app = FastAPI()
    key = Ed25519PrivateKey.generate()
    jwk = OKPAlgorithm.to_jwk(key.public_key(), as_dict=True)

    def sign(claims: dict[str, Any]) -> str:
        now = int(time.time())
        base = {"iss": "agentos-identity", "aud": "agentos", "iat": now, "exp": now + 900}
        token = {**base, "jti": str(uuid.uuid4()), **claims}
        return jwt.encode(token, key, algorithm="EdDSA", headers={"kid": KID})

    @app.get("/health/live")
    def live() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/internal/v1/jwks")
    def jwks() -> dict[str, Any]:
        return {"keys": [{**jwk, "kid": KID, "alg": "EdDSA", "use": "sig"}]}

    @app.post("/internal/v1/service-tokens")
    def service_token(body: dict[str, str]) -> dict[str, Any]:
        if body.get("service_id") not in SERVICES or not body.get("secret"):
            raise HTTPException(401)
        claims = {"typ": "service", "sub": f"service:{body['service_id']}"}
        return {"access_token": sign(claims), "token_type": "Bearer", "expires_in": 900}

    @app.get("/internal/v1/tenants/{tenant_id}/approval-requirements")
    def requirements(tenant_id: str, authorization: str = Header()) -> dict[str, Any]:
        return {"tenant_id": tenant_id, "required_actions": []}

    @app.post("/test/v1/user-tokens")
    def user_token(body: dict[str, str]) -> dict[str, str]:
        claims = {
            "typ": "access",
            "sub": body["user_id"],
            "tid": body["tenant_id"],
            "role": body["role"],
            "op": False,
            "sid": str(uuid.uuid4()),
        }
        return {"access_token": sign(claims)}

    return app


def licensing() -> FastAPI:
    app = FastAPI()

    @app.get("/health/live")
    def live() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/internal/v1/entitlements/{tenant_id}/{entitlement}")
    def entitlement(
        tenant_id: str, entitlement: str, authorization: str = Header()
    ) -> dict[str, str]:
        active = entitlement == "marketplace" and tenant_id in {NORTHWIND, CONTOSO}
        return {
            "tenant_id": tenant_id,
            "entitlement": entitlement,
            "status": "active" if active else "none",
        }

    return app


if __name__ == "__main__":
    uvicorn.run(
        {"identity": identity, "licensing": licensing}[sys.argv[1]](),
        host="0.0.0.0",  # noqa: S104
        port=8000,
    )
