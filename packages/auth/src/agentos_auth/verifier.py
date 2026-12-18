import asyncio
import time
from typing import Any, cast
from uuid import UUID

import httpx
import jwt
from jwt import PyJWK

from agentos_auth.principal import ROLE_RANK, Principal, Role

ISSUER = "agentos-identity"
AUDIENCE = "agentos"
_REQUIRED = ["exp", "iat", "sub", "typ", "jti", "iss", "aud"]


class InvalidTokenError(Exception):
    pass


class TokenVerifier:
    """Verifies identity-issued EdDSA JWTs against the identity JWKS.

    Keys are cached; an unknown key id triggers at most one refresh every `min_refresh_seconds`.
    """

    def __init__(
        self,
        jwks_url: str,
        http: httpx.AsyncClient,
        *,
        min_refresh_seconds: float = 10.0,
        leeway_seconds: int = 10,
    ) -> None:
        self._jwks_url = jwks_url
        self._http = http
        self._keys: dict[str, PyJWK] = {}
        self._last_refresh = 0.0
        self._min_refresh = min_refresh_seconds
        self._leeway = leeway_seconds
        self._lock = asyncio.Lock()

    async def _refresh(self) -> None:
        response = await self._http.get(self._jwks_url, timeout=3.0)
        response.raise_for_status()
        keys = response.json().get("keys", [])
        self._keys = {key["kid"]: PyJWK.from_dict(key) for key in keys if "kid" in key}
        self._last_refresh = time.monotonic()

    async def _key(self, kid: str) -> PyJWK:
        if kid in self._keys:
            return self._keys[kid]
        async with self._lock:
            if kid not in self._keys and time.monotonic() - self._last_refresh >= self._min_refresh:
                try:
                    await self._refresh()
                except (httpx.HTTPError, ValueError) as exc:
                    raise InvalidTokenError("signing keys unavailable") from exc
        if kid not in self._keys:
            raise InvalidTokenError("unknown signing key")
        return self._keys[kid]

    async def verify(self, token: str) -> Principal:
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as exc:
            raise InvalidTokenError("malformed token") from exc
        if header.get("alg") != "EdDSA" or not isinstance(header.get("kid"), str):
            raise InvalidTokenError("unsupported token")
        key = await self._key(header["kid"])
        try:
            claims = jwt.decode(
                token,
                key.key,
                algorithms=["EdDSA"],
                audience=AUDIENCE,
                issuer=ISSUER,
                leeway=self._leeway,
                options={"require": _REQUIRED},
            )
        except jwt.PyJWTError as exc:
            raise InvalidTokenError("invalid token") from exc
        return principal_from_claims(claims)


def principal_from_claims(claims: dict[str, Any]) -> Principal:
    kind = claims.get("typ")
    subject = str(claims["sub"])
    if kind == "service":
        if not subject.startswith("service:"):
            raise InvalidTokenError("invalid service subject")
        return Principal(subject=subject, kind="service")
    if kind != "access":
        raise InvalidTokenError("unsupported token type")
    role = claims.get("role")
    if role is not None and role not in ROLE_RANK:
        raise InvalidTokenError("unknown role")
    try:
        UUID(subject)
        tenant_id = UUID(claims["tid"]) if claims.get("tid") else None
        session_id = UUID(claims["sid"]) if claims.get("sid") else None
    except (ValueError, TypeError) as exc:
        raise InvalidTokenError("invalid identifiers") from exc
    if (tenant_id is None) != (role is None):
        raise InvalidTokenError("tenant and role must be set together")
    return Principal(
        subject=subject,
        kind="user",
        tenant_id=tenant_id,
        role=cast(Role | None, role),
        platform_operator=bool(claims.get("op", False)),
        session_id=session_id,
    )
