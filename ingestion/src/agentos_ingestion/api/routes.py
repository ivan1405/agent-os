"""Public `/api/v1/ingestion` routes and the internal usage export for FinOps and Observability."""

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

import httpx
from agentos_auth import Auth, Principal
from agentos_service_kit import ApiError, current_correlation_id
from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import ValidationError
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from agentos_ingestion.adapters import queries, remote_connections, store
from agentos_ingestion.adapters.connection_secrets import ConnectionSecrets
from agentos_ingestion.api.schemas import (
    ConnectionCreate,
    ImportRequest,
    ProjectMapping,
    ScopeSelect,
    SignInComplete,
    SignInStart,
    SourceCreate,
    SourceUpdate,
)
from agentos_ingestion.application.batches import MAX_BATCH_BYTES, NormalizedBatch, batch_items
from agentos_ingestion.application.exports import export_usage
from agentos_ingestion.config import RootConfig
from agentos_ingestion.connectors.oauth import (
    SIGN_IN_KINDS,
    OAuthProviders,
    ReauthorizationRequired,
    SignInRejected,
)
from agentos_ingestion.connectors.remote import DATAVERSE, GITHUB_REPO, GITHUB_SCOPE
from agentos_ingestion.domain.cursor import CursorCodec, InvalidCursorError

SERVICE_CALLERS = frozenset({"finops", "observability"})
PROJECT_KEY = r"^prj_[0-9a-f]{20}$"

CursorParam = Annotated[str | None, Query(max_length=1024)]
LimitParam = Annotated[int, Query(ge=1, le=100)]
ExportLimit = Annotated[int, Query(ge=1, le=1000)]
Boundary = Annotated[str | None, Query(pattern=r"^[0-9]{1,19}$")]
# The batch body is read raw so the size limit applies before parsing; declare it here.
BATCH_BODY = {
    "required": True,
    "content": {"application/json": {"schema": NormalizedBatch.model_json_schema()}},
}


@dataclass(frozen=True, slots=True)
class RouteContext:
    engine: AsyncEngine
    auth: Auth
    cursors: CursorCodec
    roots: Mapping[str, RootConfig]
    credentials: ConnectionSecrets | None = None
    providers: OAuthProviders | None = None


PROVIDER_LABELS = {
    "copilot_studio": "Copilot Studio",
    "github_copilot": "GitHub",
    "openai": "OpenAI",
    "anthropic": "Claude",
}


def _not_found(what: str) -> ApiError:
    return ApiError(404, "not_found", f"The {what} was not found.")


def _bad_cursor() -> ApiError:
    return ApiError(400, "bad_request", "The cursor is invalid.")


def _tenant(principal: Principal) -> UUID:
    if principal.tenant_id is None:
        raise ApiError(403, "forbidden", "Select a workspace first.")
    return principal.tenant_id


def build_router(ctx: RouteContext) -> APIRouter:
    auth, engine, cursors = ctx.auth, ctx.engine, ctx.cursors
    router = APIRouter()
    read_sources = Depends(auth.require("ingestion.sources.read"))
    manage_sources = Depends(auth.require("ingestion.sources.manage"))
    manage_connections = Depends(auth.require("ingestion.connections.manage"))
    run_imports = Depends(auth.require("ingestion.imports.run"))
    read_sessions = Depends(auth.require("ingestion.sessions.read"))
    manage_mappings = Depends(auth.require("ingestion.mappings.manage"))
    submit_batches = Depends(auth.require("ingestion.batches.submit"))
    export = Depends(auth.require("ingestion.usage.export"))
    service = Depends(auth.require_service(SERVICE_CALLERS))
    mapping_role = auth.manifest.action("ingestion.mappings.manage").min_role

    def position(listing: str, tenant: UUID, cursor: str | None) -> dict[str, Any] | None:
        if not cursor:
            return None
        try:
            return cursors.decode(cursor, listing, tenant)
        except InvalidCursorError as exc:
            raise _bad_cursor() from exc

    def page(
        listing: str, tenant: UUID, items: list[Any], after: dict[str, Any] | None
    ) -> dict[str, Any]:
        return {
            "items": items,
            "next_cursor": cursors.encode(listing, tenant, after) if after else None,
        }

    @router.get("/api/v1/ingestion/connections", operation_id="listConnections")
    async def list_connections(
        cursor: CursorParam = None, limit: LimitParam = 50, principal: Principal = read_sources
    ) -> dict[str, Any]:
        tenant = _tenant(principal)
        listing = f"connections:{principal.subject}"
        after = position(listing, tenant, cursor)
        async with engine.connect() as conn:
            rows = await remote_connections.list_connections(
                conn,
                tenant,
                principal.subject,
                UUID(after["id"]) if after else None,
                limit=limit + 1,
            )
        return page(
            listing,
            tenant,
            [remote_connections.view(row) for row in rows[:limit]],
            {"id": str(rows[limit - 1].id)} if len(rows) > limit else None,
        )

    @router.post("/api/v1/ingestion/connections", status_code=201, operation_id="createConnection")
    async def create_connection(
        body: ConnectionCreate, principal: Principal = manage_connections
    ) -> dict[str, Any]:
        tenant = _tenant(principal)
        if body.kind == "github_copilot" and (
            body.organization is None or not GITHUB_SCOPE.fullmatch(body.organization)
        ):
            raise ApiError(
                422,
                "validation_failed",
                "Enter a GitHub organization, owner/repository, or enterprise:<slug>.",
            )
        if body.kind != "github_copilot" and body.organization is not None:
            raise ApiError(422, "validation_failed", "GitHub scope is only for GitHub Copilot.")
        settings: dict[str, str] = {}
        if body.kind == "copilot_studio":
            if not (
                body.environment_url
                and DATAVERSE.fullmatch(body.environment_url)
                and body.tenant_id
                and body.client_id
            ):
                raise ApiError(422, "validation_failed", "Enter a Dataverse URL and Entra IDs.")
            settings = {
                "environment_url": body.environment_url.lower(),
                "tenant_id": str(body.tenant_id),
                "client_id": str(body.client_id),
            }
        elif body.environment_url or body.tenant_id or body.client_id:
            raise ApiError(
                422, "validation_failed", "Dataverse settings are only for Copilot Studio."
            )
        token = body.token.get_secret_value()
        if not token.isascii() or not token.isprintable() or any(char.isspace() for char in token):
            raise ApiError(422, "validation_failed", "The provider credential is invalid.")
        if ctx.credentials is None:
            raise ApiError(503, "dependency_unavailable", "Credential storage is not configured.")
        async with engine.begin() as conn:
            try:
                source = await queries.create_source(
                    conn,
                    tenant,
                    name=body.name.strip(),
                    kind=body.kind,
                    root=None,
                    simulated=False,
                    enabled=True,
                    poll_interval_seconds=None,
                    created_by=principal.subject,
                    imported_by=principal.subject if principal.kind == "user" else None,
                )
            except queries.ConflictError as exc:
                raise ApiError(409, "conflict", "A source with this name exists.") from exc
            source_id: UUID = source.id
            sealed = ctx.credentials.seal(tenant, source_id, token)
            return await remote_connections.add(
                conn, tenant, source_id, body.organization, sealed, settings
            )

    @router.delete(
        "/api/v1/ingestion/connections/{connection_id}",
        status_code=204,
        operation_id="deleteConnection",
    )
    async def delete_connection(
        connection_id: UUID, principal: Principal = manage_connections
    ) -> Response:
        tenant = _tenant(principal)
        async with engine.begin() as conn:
            if not await remote_connections.remove(conn, tenant, principal.subject, connection_id):
                raise _not_found("connection")
        return Response(status_code=204)

    @router.get("/api/v1/ingestion/connection-providers", operation_id="listConnectionProviders")
    async def list_connection_providers(
        principal: Principal = manage_connections,
    ) -> dict[str, Any]:
        _tenant(principal)
        providers = ctx.providers
        return {
            "items": [
                {
                    "kind": kind,
                    "sign_in": (
                        "unsupported"
                        if kind not in SIGN_IN_KINDS
                        else "available"
                        if providers is not None and providers.configured(kind)
                        else "needs_setup"
                    ),
                }
                for kind in remote_connections.REMOTE_KINDS
            ]
        }

    def sign_in_services(kind: str) -> tuple[OAuthProviders, ConnectionSecrets]:
        if ctx.credentials is None:
            raise ApiError(503, "dependency_unavailable", "Credential storage is not configured.")
        if ctx.providers is None or not ctx.providers.configured(kind):
            raise ApiError(
                409,
                "conflict",
                f"Sign-in with {PROVIDER_LABELS[kind]} needs administrator setup.",
            )
        return ctx.providers, ctx.credentials

    @router.post("/api/v1/ingestion/connections/sign-in", operation_id="startConnectionSignIn")
    async def start_connection_sign_in(
        body: SignInStart, principal: Principal = manage_connections
    ) -> dict[str, str]:
        tenant = _tenant(principal)
        providers, credentials = sign_in_services(body.kind)
        state, verifier = credentials.issue_state(tenant, principal.subject, body.kind)
        return {"authorization_url": providers.authorization_url(body.kind, state, verifier)}

    async def unique_name(conn: AsyncConnection, tenant: UUID, base: str) -> str:
        base = base[:72].strip()
        taken = await remote_connections.taken_names(conn, tenant, base)
        if base not in taken:
            return base
        return next(
            f"{base} ({n})" for n in range(2, len(taken) + 3) if f"{base} ({n})" not in taken
        )

    @router.post(
        "/api/v1/ingestion/connections/sign-in/complete",
        status_code=201,
        operation_id="completeConnectionSignIn",
    )
    async def complete_connection_sign_in(
        body: SignInComplete, principal: Principal = manage_connections
    ) -> dict[str, Any]:
        tenant = _tenant(principal)
        if ctx.credentials is None:
            raise ApiError(503, "dependency_unavailable", "Credential storage is not configured.")
        try:
            kind, verifier = ctx.credentials.open_state(tenant, principal.subject, body.state)
        except ValueError as exc:
            raise ApiError(
                400, "bad_request", "The sign-in link expired or was not started here."
            ) from exc
        providers, credentials = sign_in_services(kind)
        try:
            grant = await providers.exchange(kind, body.code.get_secret_value(), verifier)
        except (SignInRejected, ReauthorizationRequired) as exc:
            raise ApiError(
                400, "bad_request", "The provider did not accept the sign-in. Try again."
            ) from exc
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            raise ApiError(
                503, "dependency_unavailable", "The provider sign-in is unavailable."
            ) from exc
        label = PROVIDER_LABELS[kind]
        settings = {"auth": "oauth", remote_connections.PENDING: "1"}
        if grant.account:
            settings["account"] = grant.account
        async with engine.begin() as conn:
            name = await unique_name(
                conn, tenant, f"{label} ({grant.account})" if grant.account else label
            )
            try:
                source = await queries.create_source(
                    conn,
                    tenant,
                    name=name,
                    kind=kind,
                    root=None,
                    simulated=False,
                    enabled=True,
                    poll_interval_seconds=None,
                    created_by=principal.subject,
                    imported_by=principal.subject if principal.kind == "user" else None,
                )
            except queries.ConflictError as exc:
                raise ApiError(409, "conflict", "A source with this name exists.") from exc
            source_id: UUID = source.id
            sealed = credentials.seal(tenant, source_id, json.dumps(grant.credential))
            return await remote_connections.add(conn, tenant, source_id, None, sealed, settings)

    async def pending_connection(
        tenant: UUID, principal: Principal, connection_id: UUID
    ) -> tuple[Any, OAuthProviders, ConnectionSecrets]:
        async with engine.connect() as conn:
            row = await remote_connections.get(conn, tenant, principal.subject, connection_id)
        if row is None:
            raise _not_found("connection")
        settings = row.settings or {}
        if not remote_connections.signed_in(settings) or remote_connections.PENDING not in settings:
            raise ApiError(409, "conflict", "This connection is already set up.")
        providers, credentials = sign_in_services(row.kind)
        return row, providers, credentials

    async def discovered(
        tenant: UUID, row: Any, providers: OAuthProviders, credentials: ConnectionSecrets
    ) -> list[Any]:
        credential = json.loads(credentials.open(tenant, row.id, row.credential))
        try:
            found, rotated = await providers.scopes(row.kind, credential)
        except ReauthorizationRequired as exc:
            raise ApiError(
                409, "conflict", "The provider sign-in expired. Remove it and sign in again."
            ) from exc
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            raise ApiError(
                503, "dependency_unavailable", "The provider could not list what to sync."
            ) from exc
        if rotated is not None:
            async with engine.begin() as conn:
                await remote_connections.update_connection(
                    conn,
                    tenant,
                    row.id,
                    credential=credentials.seal(tenant, row.id, json.dumps(rotated)),
                )
        return found

    @router.get(
        "/api/v1/ingestion/connections/{connection_id}/scopes",
        operation_id="listConnectionScopes",
    )
    async def list_connection_scopes(
        connection_id: UUID, principal: Principal = manage_connections
    ) -> dict[str, Any]:
        tenant = _tenant(principal)
        row, providers, credentials = await pending_connection(tenant, principal, connection_id)
        found = await discovered(tenant, row, providers, credentials)
        return {
            "items": [
                {"value": s.value, "label": s.label, "description": s.description} for s in found
            ]
        }

    @router.put(
        "/api/v1/ingestion/connections/{connection_id}/scope",
        operation_id="selectConnectionScope",
    )
    async def select_connection_scope(
        connection_id: UUID, body: ScopeSelect, principal: Principal = manage_connections
    ) -> dict[str, Any]:
        tenant = _tenant(principal)
        row, providers, credentials = await pending_connection(tenant, principal, connection_id)
        if body.repository is not None and (
            row.kind != "github_copilot" or not re.fullmatch(GITHUB_REPO, body.repository)
        ):
            raise ApiError(422, "validation_failed", "Enter a repository name such as agents.")
        found = await discovered(tenant, row, providers, credentials)
        choice = next((s for s in found if s.value == body.value.lower().rstrip("/")), None)
        if choice is None and row.kind == "github_copilot":
            choice = next((s for s in found if s.value.lower() == body.value.lower()), None)
        if choice is None:
            raise ApiError(422, "validation_failed", "Choose one of the listed options.")
        settings = dict(row.settings or {})
        settings.pop(remote_connections.PENDING, None)
        organization = None
        if row.kind == "copilot_studio":
            settings["environment_url"] = choice.value
        else:
            organization = f"{choice.value}/{body.repository}" if body.repository else choice.value
        label = PROVIDER_LABELS[row.kind]
        async with engine.begin() as conn:
            current = await remote_connections.get(conn, tenant, principal.subject, connection_id)
            if current is None or remote_connections.PENDING not in (current.settings or {}):
                raise ApiError(409, "conflict", "This connection is already set up.")
            await remote_connections.rename(
                conn,
                tenant,
                connection_id,
                await unique_name(conn, tenant, f"{label} ({organization or choice.label})"),
            )
            await remote_connections.update_connection(
                conn,
                tenant,
                connection_id,
                organization=organization,
                settings=settings,
                next_sync_at=func.now(),
            )
            return await remote_connections.view_one(conn, tenant, connection_id)

    @router.get("/api/v1/ingestion/roots")
    async def list_roots(principal: Principal = read_sources) -> dict[str, Any]:
        tenant = _tenant(principal)
        return {
            "items": [
                {
                    "name": root.name,
                    "kind": root.kind,
                    "fixtures": root.fixtures,
                    "available": root.path.is_dir(),
                }
                for root in ctx.roots.values()
                if root.authorizes(tenant)
            ]
        }

    @router.get("/api/v1/ingestion/sources")
    async def list_sources(
        cursor: CursorParam = None, limit: LimitParam = 50, principal: Principal = read_sources
    ) -> dict[str, Any]:
        tenant = _tenant(principal)
        async with engine.connect() as conn:
            rows, after = await queries.list_sources(
                conn, tenant, position("sources", tenant, cursor), limit
            )
            items = [await queries.source_view(conn, tenant, row) for row in rows]
        return page("sources", tenant, items, after)

    @router.post("/api/v1/ingestion/sources", status_code=201)
    async def create_source(
        body: SourceCreate, principal: Principal = manage_sources
    ) -> dict[str, Any]:
        tenant = _tenant(principal)
        simulated = False
        owner = principal.subject if principal.kind == "user" else None
        if body.kind == "normalized_batch":
            if body.root is not None or body.poll_interval_seconds is not None:
                raise ApiError(
                    422,
                    "validation_failed",
                    "Batch sources have no root and no polling.",
                    [{"field": "root", "issue": "must be null for normalized_batch"}],
                )
        else:
            root = ctx.roots.get(body.root or "")
            if root is None or not root.authorizes(tenant):
                raise _not_found("root")
            if root.kind != body.kind:
                raise ApiError(
                    422,
                    "validation_failed",
                    "The root holds another tool's sessions.",
                    [{"field": "kind", "issue": f"root kind is {root.kind}"}],
                )
            simulated = root.fixtures
            owner = root.owner or owner
        async with engine.begin() as conn:
            try:
                row = await queries.create_source(
                    conn,
                    tenant,
                    name=body.name,
                    kind=body.kind,
                    root=body.root if body.kind != "normalized_batch" else None,
                    simulated=simulated,
                    enabled=body.enabled,
                    poll_interval_seconds=body.poll_interval_seconds,
                    created_by=principal.subject,
                    imported_by=owner,
                )
            except queries.ConflictError as exc:
                raise ApiError(409, "conflict", "A source with this name exists.") from exc
            return await queries.source_view(conn, tenant, row)

    @router.get("/api/v1/ingestion/sources/{source_id}")
    async def get_source(source_id: UUID, principal: Principal = read_sources) -> dict[str, Any]:
        tenant = _tenant(principal)
        async with engine.connect() as conn:
            row = await queries.get_source_row(conn, tenant, source_id)
            if row is None or row.kind in remote_connections.REMOTE_KINDS:
                raise _not_found("source")
            return await queries.source_view(conn, tenant, row)

    @router.patch("/api/v1/ingestion/sources/{source_id}", operation_id="updateSource")
    async def update_source(
        source_id: UUID, body: SourceUpdate, principal: Principal = manage_sources
    ) -> dict[str, Any]:
        tenant = _tenant(principal)
        changes = {name: getattr(body, name) for name in body.model_fields_set}
        if not changes:
            raise ApiError(422, "validation_failed", "Nothing to update.")
        if "agent_id" in changes and not principal.satisfies(mapping_role):
            raise ApiError(403, "forbidden", "You do not have permission for this action.")
        if changes.get("name", "") is None or ("enabled" in changes and changes["enabled"] is None):
            raise ApiError(422, "validation_failed", "name and enabled cannot be null.")
        async with engine.begin() as conn:
            existing = await queries.get_source_row(conn, tenant, source_id)
            if existing is None or existing.kind in remote_connections.REMOTE_KINDS:
                raise _not_found("source")
            if existing.kind == "normalized_batch" and changes.get("poll_interval_seconds"):
                raise ApiError(422, "validation_failed", "Batch sources cannot poll.")
            try:
                row = await queries.update_source(conn, tenant, source_id, changes)
            except queries.ConflictError as exc:
                raise ApiError(409, "conflict", "A source with this name exists.") from exc
            assert row is not None
            if "agent_id" in changes:
                await queries.reattribute(
                    conn, tenant, source_id=source_id, correlation_id=current_correlation_id()
                )
            return await queries.source_view(conn, tenant, row)

    @router.get("/api/v1/ingestion/sources/{source_id}/imports")
    async def list_imports(
        source_id: UUID,
        cursor: CursorParam = None,
        limit: LimitParam = 50,
        principal: Principal = read_sources,
    ) -> dict[str, Any]:
        tenant = _tenant(principal)
        async with engine.connect() as conn:
            source = await queries.get_source_row(conn, tenant, source_id)
            if source is None or source.kind in remote_connections.REMOTE_KINDS:
                raise _not_found("source")
            listing = f"imports:{source_id}"
            rows, after = await queries.list_runs(
                conn, tenant, source_id, position(listing, tenant, cursor), limit
            )
        return page(listing, tenant, [queries.run_view(row) for row in rows], after)

    @router.post(
        "/api/v1/ingestion/sources/{source_id}/imports", status_code=202, operation_id="startImport"
    )
    async def start_import(
        source_id: UUID, body: ImportRequest, principal: Principal = run_imports
    ) -> dict[str, Any]:
        tenant = _tenant(principal)
        async with engine.begin() as conn:
            source = await queries.get_source_row(conn, tenant, source_id)
            if source is None or source.kind in remote_connections.REMOTE_KINDS:
                raise _not_found("source")
            if source.kind == "normalized_batch":
                raise ApiError(409, "conflict", "Batch sources import through /batches.")
            if not source.enabled:
                raise ApiError(409, "conflict", "The source is disabled.")
            try:
                run = await queries.create_run(
                    conn, tenant, source_id, body.mode, requested_by=principal.subject
                )
            except queries.ConflictError as exc:
                raise ApiError(409, "conflict", "An import is already queued or running.") from exc
        return queries.run_view(run)

    @router.get("/api/v1/ingestion/imports/{import_id}")
    async def get_import(import_id: UUID, principal: Principal = read_sources) -> dict[str, Any]:
        tenant = _tenant(principal)
        async with engine.connect() as conn:
            run = await queries.get_run(conn, tenant, import_id)
        if run is None:
            raise _not_found("import")
        return queries.run_view(run)

    @router.get("/api/v1/ingestion/sources/{source_id}/quarantine")
    async def list_quarantine(
        source_id: UUID,
        cursor: CursorParam = None,
        limit: LimitParam = 50,
        principal: Principal = read_sources,
    ) -> dict[str, Any]:
        tenant = _tenant(principal)
        listing = f"quarantine:{source_id}"
        async with engine.connect() as conn:
            if await queries.get_source_row(conn, tenant, source_id) is None:
                raise _not_found("source")
            items, after = await queries.list_quarantine(
                conn, tenant, source_id, position(listing, tenant, cursor), limit
            )
        return page(listing, tenant, items, after)

    @router.get("/api/v1/ingestion/sessions", operation_id="listSessions")
    async def list_sessions(
        cursor: CursorParam = None,
        limit: LimitParam = 50,
        kind: Annotated[str | None, Query(pattern="^(claude_code|codex|copilot)$")] = None,
        source_id: UUID | None = None,
        agent_id: UUID | None = None,
        mapped: bool | None = None,
        project_key: Annotated[str | None, Query(pattern=r"^(prj_[0-9a-f]{20}|none)$")] = None,
        imported_by: Annotated[str | None, Query(pattern="^me$")] = None,
        principal: Principal = read_sessions,
    ) -> dict[str, Any]:
        tenant = _tenant(principal)
        owner = principal.subject if imported_by == "me" else None
        filters = f"{kind}:{source_id}:{agent_id}:{mapped}:{project_key}:{owner}"
        listing = f"sessions:{filters}"
        async with engine.connect() as conn:
            items, after = await queries.list_sessions(
                conn,
                tenant,
                position(listing, tenant, cursor),
                limit,
                kind=kind,
                source_id=source_id,
                agent_id=agent_id,
                mapped=mapped,
                project_key=project_key,
                imported_by=owner,
            )
        return page(listing, tenant, items, after)

    @router.get("/api/v1/ingestion/sessions/by-project", operation_id="listSessionProjects")
    async def list_session_projects(
        cursor: CursorParam = None,
        limit: LimitParam = 50,
        kind: Annotated[str | None, Query(pattern="^(claude_code|codex|copilot)$")] = None,
        mapped: bool | None = None,
        imported_by: Annotated[str | None, Query(pattern="^me$")] = None,
        principal: Principal = read_sessions,
    ) -> dict[str, Any]:
        tenant = _tenant(principal)
        owner = principal.subject if imported_by == "me" else None
        listing = f"session-projects:{kind}:{mapped}:{owner}"
        async with engine.connect() as conn:
            items, after = await queries.list_session_projects(
                conn,
                tenant,
                position(listing, tenant, cursor),
                limit,
                kind=kind,
                imported_by=owner,
                mapped=mapped,
            )
        return page(listing, tenant, items, after)

    @router.get("/api/v1/ingestion/sessions/{session_ref}", operation_id="getSession")
    async def get_session(
        session_ref: UUID, principal: Principal = read_sessions
    ) -> dict[str, Any]:
        tenant = _tenant(principal)
        async with engine.connect() as conn:
            view = await queries.get_session(conn, tenant, session_ref)
        if view is None:
            raise _not_found("session")
        return view

    @router.get("/api/v1/ingestion/projects", operation_id="listProjects")
    async def list_projects(
        cursor: CursorParam = None, limit: LimitParam = 50, principal: Principal = read_sessions
    ) -> dict[str, Any]:
        tenant = _tenant(principal)
        async with engine.connect() as conn:
            items, after = await queries.list_projects(
                conn, tenant, position("projects", tenant, cursor), limit
            )
        return page("projects", tenant, items, after)

    @router.get("/api/v1/ingestion/projects/{project_key}", operation_id="getProject")
    async def get_project(project_key: str, principal: Principal = read_sessions) -> dict[str, Any]:
        tenant = _tenant(principal)
        if not re.match(PROJECT_KEY, project_key):
            raise _not_found("project")
        async with engine.connect() as conn:
            view = await queries.get_project(conn, tenant, project_key)
        if view is None:
            raise _not_found("project")
        return view

    @router.get("/api/v1/ingestion/tools", operation_id="listTools")
    async def list_tools(principal: Principal = read_sessions) -> dict[str, Any]:
        tenant = _tenant(principal)
        async with engine.connect() as conn:
            return {"items": await queries.list_tools(conn, tenant)}

    @router.put("/api/v1/ingestion/projects/{project_key}/mapping", operation_id="mapProject")
    async def map_project(
        project_key: str,
        body: ProjectMapping,
        principal: Principal = manage_mappings,
    ) -> dict[str, Any]:
        tenant = _tenant(principal)
        if not re.match(PROJECT_KEY, project_key):
            raise _not_found("project")
        changes = {name: getattr(body, name) for name in body.model_fields_set}
        if not changes:
            raise ApiError(422, "validation_failed", "Nothing to update.")
        async with engine.begin() as conn:
            view = await queries.map_project(
                conn,
                tenant,
                project_key,
                changes=changes,
                updated_by=principal.subject,
            )
            if view is not None and "agent_id" in changes:
                await queries.reattribute(
                    conn, tenant, project_key=project_key, correlation_id=current_correlation_id()
                )
        if view is None:
            raise _not_found("project")
        return view

    @router.post("/api/v1/ingestion/batches", openapi_extra={"requestBody": BATCH_BODY})
    async def submit_batch(
        request: Request, principal: Principal = submit_batches
    ) -> dict[str, Any]:
        tenant = _tenant(principal)
        declared = request.headers.get("content-length")
        if declared and declared.isdigit() and int(declared) > MAX_BATCH_BYTES:
            raise ApiError(413, "bad_request", "The batch exceeds 8 MiB.")
        raw = await request.body()
        if len(raw) > MAX_BATCH_BYTES:
            raise ApiError(413, "bad_request", "The batch exceeds 8 MiB.")
        try:
            batch = NormalizedBatch.model_validate_json(raw)
        except ValidationError as exc:
            details = [
                {"field": ".".join(str(part) for part in error["loc"]), "issue": error["msg"]}
                for error in exc.errors(include_input=False)[:20]
            ]
            raise ApiError(422, "validation_failed", "The batch is invalid.", details) from exc
        items, rejected = batch_items(batch)
        async with engine.begin() as conn:
            source = await queries.get_source_row(conn, tenant, batch.source_id)
            if source is None:
                raise _not_found("source")
            if source.kind != "normalized_batch":
                raise ApiError(409, "conflict", "This source does not accept batches.")
            if not source.enabled:
                raise ApiError(409, "conflict", "The source is disabled.")
            try:
                run = await queries.create_run(
                    conn,
                    tenant,
                    source.id,
                    "batch",
                    requested_by=principal.subject,
                    status="running",
                )
            except queries.ConflictError as exc:
                raise ApiError(409, "conflict", "Another batch is being processed.") from exc
            ref = store.SourceRef(source.id, tenant, "normalized_batch", source.simulated)
            outcome = await store.persist_chunk(
                conn, ref, items, run_id=run.id, file=None, settle_all=True
            )
            await store.flush_sessions(conn, tenant, correlation_id=str(run.id))
            counts = {
                "accepted": outcome.counts.accepted,
                "duplicate": outcome.counts.duplicate,
                "skipped": outcome.counts.skipped,
                "failed": outcome.counts.failed,
            }
            await queries.finish_run(
                conn,
                tenant,
                run.id,
                status="succeeded",
                counts=counts,
                files={"seen": 0, "read": 0, "skipped": 0, "rotated": 0},
                usage_recorded=outcome.usage_recorded,
                error_code=None,
                error_files=None,
            )
        return {
            "import_id": str(run.id),
            "counts": counts,
            "usage_recorded": outcome.usage_recorded,
            "rejected": rejected,
        }

    async def _export(
        tenant: UUID,
        cursor: str | None,
        limit: int,
        occurred_from: datetime | None,
        occurred_to: datetime | None,
        since_boundary: str | None,
    ) -> dict[str, Any]:
        for value in (occurred_from, occurred_to):
            if value is not None and value.tzinfo is None:
                raise ApiError(400, "bad_request", "Timestamps need a timezone.")
        async with engine.connect() as conn:
            try:
                return await export_usage(
                    conn,
                    cursors,
                    tenant,
                    cursor=cursor,
                    limit=limit,
                    occurred_from=occurred_from,
                    occurred_to=occurred_to,
                    since_boundary=int(since_boundary) if since_boundary else None,
                )
            except InvalidCursorError as exc:
                raise _bad_cursor() from exc

    @router.get("/api/v1/ingestion/usage")
    async def usage(
        cursor: CursorParam = None,
        limit: ExportLimit = 200,
        occurred_from: datetime | None = None,
        occurred_to: datetime | None = None,
        since_boundary: Boundary = None,
        principal: Principal = export,
    ) -> dict[str, Any]:
        return await _export(
            _tenant(principal), cursor, limit, occurred_from, occurred_to, since_boundary
        )

    @router.get("/internal/v1/tenants/{tenant_id}/usage")
    async def internal_usage(
        tenant_id: UUID,
        cursor: CursorParam = None,
        limit: ExportLimit = 200,
        occurred_from: datetime | None = None,
        occurred_to: datetime | None = None,
        since_boundary: Boundary = None,
        principal: Principal = service,
    ) -> dict[str, Any]:
        assert auth.entitlements is not None
        await auth.entitlements.require(tenant_id, auth.manifest.entitlement or "ingestion")
        return await _export(tenant_id, cursor, limit, occurred_from, occurred_to, since_boundary)

    return router
