"""Claim sets from contracts/auth/claims.schema.json."""

from typing import Any
from uuid import UUID

from agentos_identity.domain.models import Role

ISSUER = "agentos-identity"
AUDIENCE = "agentos"


def access_claims(
    *,
    user_id: UUID,
    tenant_id: UUID | None,
    role: Role | None,
    platform_operator: bool,
    session_id: UUID,
    issued_at: int,
    ttl_seconds: int,
    token_id: str,
) -> dict[str, Any]:
    if (tenant_id is None) != (role is None):
        raise ValueError("tenant and role must be set together")
    claims: dict[str, Any] = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "typ": "access",
        "sub": str(user_id),
        "op": platform_operator,
        "sid": str(session_id),
        "iat": issued_at,
        "exp": issued_at + ttl_seconds,
        "jti": token_id,
    }
    if tenant_id is not None:
        claims["tid"] = str(tenant_id)
        claims["role"] = role
    return claims


def service_claims(
    *, service_id: str, issued_at: int, ttl_seconds: int, token_id: str
) -> dict[str, Any]:
    return {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "typ": "service",
        "sub": f"service:{service_id}",
        "iat": issued_at,
        "exp": issued_at + ttl_seconds,
        "jti": token_id,
    }
