from collections.abc import Awaitable, Callable
from typing import Annotated

from agentos_auth import Auth, Principal
from fastapi import Depends, Header, Query, Request

from agentos_registry.application.errors import PreconditionFailed
from agentos_registry.application.service import RegistryService
from agentos_registry.domain.model import Actor

IDEMPOTENCY_PATTERN = r"^[A-Za-z0-9._:-]+$"

OptionalIdempotencyKey = Annotated[
    str | None,
    Header(alias="Idempotency-Key", min_length=1, max_length=128, pattern=IDEMPOTENCY_PATTERN),
]
RequiredIdempotencyKey = Annotated[
    str,
    Header(alias="Idempotency-Key", min_length=1, max_length=128, pattern=IDEMPOTENCY_PATTERN),
]
Limit = Annotated[int, Query(ge=1, le=100)]
Cursor = Annotated[str | None, Query(max_length=512)]


def get_service(request: Request) -> RegistryService:
    service: RegistryService = request.app.state.service
    return service


Service = Annotated[RegistryService, Depends(get_service)]


def actor_for(auth: Auth, action: str) -> Callable[[Request], Awaitable[Actor]]:
    require = auth.require(action)

    async def dependency(request: Request) -> Actor:
        principal: Principal = await require(request)
        assert principal.tenant_id is not None and principal.role is not None
        return Actor(principal.tenant_id, principal.user_id, principal.role)

    return dependency


def parse_if_match(value: str | None) -> int | None:
    if value is None:
        return None
    text = value.strip().removeprefix("W/").strip('"')
    if not text.isdigit():
        raise PreconditionFailed("If-Match must be the agent ETag.")
    return int(text)


def etag(revision: int) -> str:
    return f'"{revision}"'
