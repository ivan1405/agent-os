"""Service-to-service routes under /internal/v1 (never exposed by the gateway)."""

from typing import Annotated, Any
from uuid import UUID

from agentos_auth import Auth, Principal
from fastapi import APIRouter, Depends, Path, Query, Response, status
from pydantic import BaseModel

from agentos_registry.api import schemas
from agentos_registry.api.deps import Cursor, RequiredIdempotencyKey, Service
from agentos_registry.api.serializers import decision_out, internal_agent, internal_version
from agentos_registry.domain.model import AccessAction

REPLAY = "Idempotent replay: the resource the original request created."

STUDIO = {"studio"}
AGENT_READERS = {
    "marketplace",
    "studio",
    "runtime",
    "distribution",
    "evaluations",
    "governance",
    "observability",
}
VERSION_READERS = {"runtime", "distribution", "evaluations", "studio", "governance"}
ACCESS_CHECKERS = {"runtime", "distribution", "evaluations", "marketplace", "studio", "governance"}
CATALOG_READERS = {"marketplace", "observability", "distribution"}


def _dump(model: BaseModel | None) -> dict[str, Any] | None:
    return model.model_dump(mode="json", exclude_none=True) if model is not None else None


def internal_router(auth: Auth) -> APIRouter:
    router = APIRouter(prefix="/internal/v1", tags=["internal"])

    def caller(allowed: set[str]) -> Any:
        return Depends(auth.require_service(allowed))

    @router.post(
        "/agents",
        response_model=schemas.InternalAgentOut,
        status_code=status.HTTP_201_CREATED,
        responses={200: {"model": schemas.InternalAgentOut, "description": REPLAY}},
    )
    async def create_native_agent(
        body: schemas.NativeAgentCreate,
        service: Service,
        response: Response,
        idempotency_key: RequiredIdempotencyKey,
        _: Annotated[Principal, caller(STUDIO)],
    ) -> dict[str, Any]:
        bundle, created = await service.create_native_agent(
            body.model_dump(mode="python"), idempotency_key
        )
        response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
        return internal_agent(bundle)

    @router.get("/agents/{agent_id}", response_model=schemas.InternalAgentOut)
    async def get_agent(
        agent_id: UUID,
        tenant_id: UUID,
        service: Service,
        _: Annotated[Principal, caller(AGENT_READERS)],
    ) -> dict[str, Any]:
        return internal_agent(await service.get_internal_agent(tenant_id, agent_id))

    @router.post(
        "/agents/{agent_id}/versions",
        response_model=schemas.InternalVersionOut,
        status_code=status.HTTP_201_CREATED,
        responses={200: {"model": schemas.InternalVersionOut, "description": REPLAY}},
    )
    async def create_native_version(
        agent_id: UUID,
        body: schemas.NativeVersionCreate,
        service: Service,
        response: Response,
        idempotency_key: RequiredIdempotencyKey,
        _: Annotated[Principal, caller(STUDIO)],
    ) -> dict[str, Any]:
        snapshot = body.snapshot
        data = {
            "tenant_id": body.tenant_id,
            "published_by": body.published_by,
            "published_by_role": body.published_by_role,
            "source_ref": _dump(body.source_ref),
            "snapshot": {
                "instructions": snapshot.instructions,
                "model": _dump(snapshot.model),
                "tools": list(snapshot.tools),
                "input_schema": snapshot.input_schema,
                "pricing_ref": _dump(snapshot.pricing_ref),
                "capabilities": snapshot.capabilities,
            },
        }
        version, kind, created = await service.create_native_version(
            agent_id, data, idempotency_key
        )
        response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
        return internal_version(version, kind)

    @router.get("/agents/{agent_id}/versions/{version}", response_model=schemas.InternalVersionOut)
    async def get_version(
        agent_id: UUID,
        version: Annotated[int, Path(ge=1)],
        tenant_id: UUID,
        service: Service,
        _: Annotated[Principal, caller(VERSION_READERS)],
    ) -> dict[str, Any]:
        found, kind = await service.get_internal_version(tenant_id, agent_id, version)
        return internal_version(found, kind)

    @router.post("/access-checks", response_model=schemas.AccessDecisionOut)
    async def check_access(
        body: schemas.AccessCheckRequest,
        service: Service,
        _: Annotated[Principal, caller(ACCESS_CHECKERS)],
    ) -> dict[str, Any]:
        decision, agent = await service.check_access(
            body.tenant_id,
            body.principal.user_id,
            body.principal.role,
            AccessAction(body.action),
            body.agent_id,
            body.version,
        )
        return decision_out(decision, agent, body.agent_id)

    @router.get("/catalog/agents", response_model=schemas.CatalogPage)
    async def export_catalog(
        service: Service,
        _: Annotated[Principal, caller(CATALOG_READERS)],
        tenant_id: UUID | None = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 100,
        cursor: Cursor = None,
    ) -> dict[str, Any]:
        page = await service.export_catalog(tenant_id, cursor, limit)
        return {
            "items": [internal_agent(bundle) for bundle in page.items],
            "next_cursor": page.next_cursor,
        }

    return router
