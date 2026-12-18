from collections.abc import Awaitable, Callable, Collection

from agentos_service_kit import ApiError
from fastapi import Request

from agentos_auth.entitlements import EntitlementClient
from agentos_auth.manifest import ModuleManifest
from agentos_auth.principal import Principal
from agentos_auth.verifier import InvalidTokenError, TokenVerifier

ACCESS_COOKIE = "agentos_at"
PrincipalDependency = Callable[[Request], Awaitable[Principal]]


def bearer_token(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    scheme, _, value = header.partition(" ")
    if scheme.lower() == "bearer" and value:
        return value.strip()
    return request.cookies.get(ACCESS_COOKIE)


class Auth:
    """FastAPI dependencies that enforce module.yaml actions for one service."""

    def __init__(
        self,
        verifier: TokenVerifier,
        manifest: ModuleManifest,
        entitlements: EntitlementClient | None = None,
    ) -> None:
        self.verifier = verifier
        self.manifest = manifest
        self.entitlements = entitlements

    async def principal(self, request: Request) -> Principal:
        token = bearer_token(request)
        if not token:
            raise ApiError(401, "unauthenticated", "Sign in to continue.")
        try:
            return await self.verifier.verify(token)
        except InvalidTokenError as exc:
            raise ApiError(401, "unauthenticated", "Your session is invalid or expired.") from exc

    def require(self, action_id: str) -> PrincipalDependency:
        action = self.manifest.action(action_id)
        entitlement = self.manifest.entitlement if action.licensed else None
        if entitlement and self.entitlements is None:
            raise RuntimeError(f"{action_id} is licensed but no entitlement client is configured")

        async def dependency(request: Request) -> Principal:
            principal = await self.principal(request)
            if not principal.satisfies(action.min_role):
                raise ApiError(403, "forbidden", "You do not have permission for this action.")
            if entitlement and self.entitlements and principal.tenant_id:
                await self.entitlements.require(principal.tenant_id, entitlement)
            return principal

        return dependency

    def require_service(self, allowed: Collection[str]) -> PrincipalDependency:
        allowed_ids = frozenset(allowed)

        async def dependency(request: Request) -> Principal:
            principal = await self.principal(request)
            if principal.kind != "service" or principal.service_id not in allowed_ids:
                raise ApiError(403, "forbidden", "This endpoint is for internal services.")
            return principal

        return dependency
