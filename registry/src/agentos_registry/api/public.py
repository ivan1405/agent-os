"""Public routes under /api/v1/registry (gateway-exposed, user tokens)."""

from typing import Annotated, Any
from uuid import UUID

from agentos_auth import Auth
from fastapi import APIRouter, Depends, File, Header, Path, Query, Response, UploadFile, status
from pydantic import BaseModel

from agentos_registry.api import schemas
from agentos_registry.api.deps import (
    Cursor,
    Limit,
    OptionalIdempotencyKey,
    Service,
    actor_for,
    etag,
    parse_if_match,
)
from agentos_registry.api.serializers import (
    agent_out,
    duplicate_cluster_out,
    grant_out,
    import_out,
    public_version,
    similar_agent_out,
)
from agentos_registry.api.serializers import version_summary as summary_out
from agentos_registry.application.ports import AgentFilters
from agentos_registry.domain.agent_card import MAX_CARD_BYTES
from agentos_registry.domain.model import Actor, AgentKind, ImportStatus, Lifecycle, Visibility

REPLAY = "Idempotent replay: the resource the original request created."

PREFIX = "/api/v1/registry"
VersionNumber = Annotated[int, Path(ge=1)]


def _nested(model: BaseModel | None) -> dict[str, Any] | None:
    return model.model_dump(mode="json", exclude_none=True) if model is not None else None


def public_router(auth: Auth) -> APIRouter:
    router = APIRouter(prefix=PREFIX, tags=["registry"])
    Reader = Annotated[Actor, Depends(actor_for(auth, "registry.agents.read"))]
    Registrar = Annotated[Actor, Depends(actor_for(auth, "registry.agents.register"))]
    Manager = Annotated[Actor, Depends(actor_for(auth, "registry.agents.manage"))]
    Publisher = Annotated[Actor, Depends(actor_for(auth, "registry.versions.publish"))]
    Importer = Annotated[Actor, Depends(actor_for(auth, "registry.imports.manage"))]

    @router.get("/agents", response_model=schemas.AgentPage)
    async def list_agents(
        service: Service,
        actor: Reader,
        q: Annotated[str | None, Query(max_length=120)] = None,
        kind: AgentKind | None = None,
        team: Annotated[str | None, Query(max_length=80)] = None,
        tag: Annotated[str | None, Query(max_length=40)] = None,
        lifecycle: Lifecycle | None = None,
        visibility: Visibility | None = None,
        owner_id: UUID | None = None,
        limit: Limit = 25,
        cursor: Cursor = None,
    ) -> dict[str, Any]:
        filters = AgentFilters(q, kind, team, tag, lifecycle, visibility, owner_id)
        page = await service.list_agents(actor, filters, cursor, limit)
        return {
            "items": [agent_out(view, actor) for view in page.items],
            "next_cursor": page.next_cursor,
        }

    @router.post(
        "/agents",
        response_model=schemas.AgentOut,
        status_code=status.HTTP_201_CREATED,
        responses={200: {"model": schemas.AgentOut, "description": REPLAY}},
    )
    async def register_agent(
        body: schemas.AgentRegistration,
        service: Service,
        actor: Registrar,
        response: Response,
        idempotency_key: OptionalIdempotencyKey = None,
    ) -> dict[str, Any]:
        view, created = await service.register_agent(
            actor, body.model_dump(mode="python"), idempotency_key
        )
        response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
        response.headers["Location"] = f"{PREFIX}/agents/{view.agent.id}"
        response.headers["ETag"] = etag(view.agent.revision)
        return agent_out(view, actor)

    @router.post(
        "/agents/cloud",
        operation_id="registerCloudAgent",
        response_model=schemas.AgentOut,
        status_code=status.HTTP_201_CREATED,
        responses={200: {"model": schemas.AgentOut, "description": REPLAY}},
    )
    async def register_cloud_agent(
        body: schemas.CloudAgentRegistration,
        service: Service,
        actor: Registrar,
        response: Response,
        _publisher: Publisher,
    ) -> dict[str, Any]:
        view, created = await service.register_cloud_agent(actor, body.model_dump(mode="json"))
        response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
        response.headers["Location"] = f"{PREFIX}/agents/{view.agent.id}"
        response.headers["ETag"] = etag(view.agent.revision)
        return agent_out(view, actor)

    @router.post(
        "/agents/similar", operation_id="findSimilarAgents", response_model=schemas.SimilarAgentList
    )
    async def find_similar_agents(
        body: schemas.SimilarAgentsQuery, service: Service, actor: Reader
    ) -> dict[str, Any]:
        matches = await service.find_similar_agents(
            actor,
            name=body.name,
            description=body.description,
            capabilities=body.capabilities,
            tags=body.tags,
            exclude_agent_id=body.exclude_agent_id,
            limit=body.limit,
        )
        return {"items": [similar_agent_out(match, actor) for match in matches]}

    @router.get("/agents/{agent_id}", response_model=schemas.AgentOut)
    async def get_agent(
        agent_id: UUID, service: Service, actor: Reader, response: Response
    ) -> dict[str, Any]:
        view = await service.get_agent(actor, agent_id)
        response.headers["ETag"] = etag(view.agent.revision)
        return agent_out(view, actor)

    @router.get(
        "/agents/{agent_id}/similar",
        operation_id="listSimilarAgents",
        response_model=schemas.SimilarAgentList,
    )
    async def list_similar_agents(
        agent_id: UUID, service: Service, actor: Reader, limit: Limit = 5
    ) -> dict[str, Any]:
        matches = await service.list_similar_agents(actor, agent_id, limit=limit)
        return {"items": [similar_agent_out(match, actor) for match in matches]}

    @router.get(
        "/duplicates",
        operation_id="listDuplicateClusters",
        response_model=schemas.DuplicateClusterList,
    )
    async def list_duplicate_clusters(
        service: Service, actor: Reader, limit: Limit = 20
    ) -> dict[str, Any]:
        clusters = await service.list_duplicate_clusters(actor, limit=limit)
        return {
            "items": [duplicate_cluster_out(cluster, actor) for cluster in clusters],
            "total_agents_in_clusters": sum(len(cluster.agents) for cluster in clusters),
        }

    @router.patch("/agents/{agent_id}", response_model=schemas.AgentOut)
    async def update_agent(
        agent_id: UUID,
        body: schemas.AgentUpdate,
        service: Service,
        actor: Manager,
        response: Response,
        if_match: Annotated[str | None, Header(alias="If-Match")] = None,
    ) -> dict[str, Any]:
        changes = body.model_dump(mode="python", exclude_unset=True)
        view = await service.update_agent(actor, agent_id, changes, parse_if_match(if_match))
        response.headers["ETag"] = etag(view.agent.revision)
        return agent_out(view, actor)

    @router.get("/agents/{agent_id}/versions", response_model=schemas.VersionPage)
    async def list_versions(
        agent_id: UUID, service: Service, actor: Reader, limit: Limit = 25, cursor: Cursor = None
    ) -> dict[str, Any]:
        page = await service.list_versions(actor, agent_id, cursor, limit)
        return {"items": [summary_out(v) for v in page.items], "next_cursor": page.next_cursor}

    @router.post(
        "/agents/{agent_id}/versions",
        response_model=schemas.PublicVersionOut,
        status_code=status.HTTP_201_CREATED,
        responses={200: {"model": schemas.PublicVersionOut, "description": REPLAY}},
    )
    async def publish_version(
        agent_id: UUID,
        body: schemas.ExternalVersionRequest,
        service: Service,
        actor: Publisher,
        response: Response,
        idempotency_key: OptionalIdempotencyKey = None,
    ) -> dict[str, Any]:
        data = {
            "model": _nested(body.model),
            "tools": list(body.tools),
            "input_schema": body.input_schema,
            "pricing_ref": _nested(body.pricing_ref),
            "endpoint": body.endpoint.model_dump(mode="json") if body.endpoint else None,
            "capabilities": body.capabilities,
            "external_version": body.external_version,
        }
        version, created = await service.publish_external_version(
            actor, agent_id, data, idempotency_key
        )
        response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
        response.headers["Location"] = f"{PREFIX}/agents/{agent_id}/versions/{version.version}"
        return public_version(version)

    @router.get("/agents/{agent_id}/versions/{version}", response_model=schemas.PublicVersionOut)
    async def get_version(
        agent_id: UUID, version: VersionNumber, service: Service, actor: Reader
    ) -> dict[str, Any]:
        return public_version(await service.get_version(actor, agent_id, version))

    @router.post(
        "/agents/{agent_id}/versions/{version}/withdraw", response_model=schemas.PublicVersionOut
    )
    async def withdraw_version(
        agent_id: UUID,
        version: VersionNumber,
        service: Service,
        actor: Publisher,
        body: schemas.WithdrawRequest | None = None,
    ) -> dict[str, Any]:
        reason = body.reason if body else None
        return public_version(await service.withdraw_version(actor, agent_id, version, reason))

    @router.get("/agents/{agent_id}/grants", response_model=schemas.GrantList)
    async def list_grants(agent_id: UUID, service: Service, actor: Reader) -> dict[str, Any]:
        grants = await service.list_grants(actor, agent_id)
        return {"items": [grant_out(grant) for grant in grants]}

    @router.put("/agents/{agent_id}/grants/{user_id}", response_model=schemas.GrantOut)
    async def put_grant(
        agent_id: UUID,
        user_id: UUID,
        body: schemas.GrantRequest,
        service: Service,
        actor: Manager,
    ) -> dict[str, Any]:
        return grant_out(await service.put_grant(actor, agent_id, user_id, body.permission))

    @router.delete("/agents/{agent_id}/grants/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
    async def delete_grant(
        agent_id: UUID, user_id: UUID, service: Service, actor: Manager
    ) -> Response:
        await service.delete_grant(actor, agent_id, user_id)
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @router.get("/imports", response_model=schemas.ImportPage)
    async def list_imports(
        service: Service,
        actor: Importer,
        status_filter: Annotated[ImportStatus | None, Query(alias="status")] = None,
        limit: Limit = 25,
        cursor: Cursor = None,
    ) -> dict[str, Any]:
        page = await service.list_imports(actor, status_filter, cursor, limit)
        return {"items": [import_out(i) for i in page.items], "next_cursor": page.next_cursor}

    @router.post(
        "/imports/a2a", response_model=schemas.CardImportOut, status_code=status.HTTP_201_CREATED
    )
    async def upload_card(
        service: Service, actor: Importer, file: Annotated[UploadFile, File()]
    ) -> dict[str, Any]:
        raw = await file.read(MAX_CARD_BYTES + 1)
        return import_out(await service.upload_card(actor, raw))

    @router.get("/imports/{import_id}", response_model=schemas.CardImportOut)
    async def get_import(import_id: UUID, service: Service, actor: Importer) -> dict[str, Any]:
        return import_out(await service.get_import(actor, import_id))

    @router.post(
        "/imports/{import_id}/approve",
        response_model=schemas.ApprovalOut,
        response_model_by_alias=True,
        status_code=status.HTTP_201_CREATED,
    )
    async def approve_import(
        import_id: UUID, body: schemas.ImportApproval, service: Service, actor: Importer
    ) -> dict[str, Any]:
        item, view = await service.approve_import(actor, import_id, body.model_dump(mode="python"))
        return {"import": import_out(item), "agent": agent_out(view, actor)}

    @router.post("/imports/{import_id}/reject", response_model=schemas.CardImportOut)
    async def reject_import(import_id: UUID, service: Service, actor: Importer) -> dict[str, Any]:
        return import_out(await service.reject_import(actor, import_id))

    return router
