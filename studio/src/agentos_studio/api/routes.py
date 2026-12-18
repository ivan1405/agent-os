from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from agentos_auth import Auth, Principal
from agentos_service_kit import ApiError
from fastapi import APIRouter, Depends, Header, Query
from fastapi.responses import JSONResponse
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    StringConstraints,
)
from sqlalchemy.engine import Row

from agentos_studio.application.cursors import CursorCodec, InvalidCursor
from agentos_studio.application.drafts import DraftService
from agentos_studio.application.ports import (
    Actor,
    DraftNotFound,
    IdempotencyConflict,
    InvalidDraft,
    PreconditionFailed,
    RegistryRejected,
    RegistryUnavailable,
    VersionNotFound,
)
from agentos_studio.domain.definition import (
    FIELDS,
    INTEGER_PARAMETERS,
    LOCAL_MODELS,
    PARAMETER_RANGES,
    etag,
    parse_if_match,
)

KEY_PATTERN = r"^[A-Za-z0-9._:-]+$"
NOT_NULL = ("name", "description", "instructions", "tools", "test_inputs", "visibility")
ToolId = Annotated[str, StringConstraints(min_length=1, max_length=80)]
Parameter = StrictBool | StrictInt | StrictFloat | StrictStr
Visibility = Literal["private", "restricted", "tenant"]
IdempotencyKey = Annotated[
    str, Header(alias="Idempotency-Key", min_length=1, max_length=128, pattern=KEY_PATTERN)
]
IfMatch = Annotated[str | None, Header(alias="If-Match", max_length=512)]
Cursor = Annotated[str | None, Query(max_length=512)]
Limit = Annotated[int, Query(ge=1, le=100)]


class ModelIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: str = Field(min_length=1, max_length=60)
    model: str = Field(min_length=1, max_length=120)
    parameters: dict[str, Parameter] = Field(default_factory=dict, max_length=10)


class DraftIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2000)
    instructions: str = Field(default="", max_length=20000)
    model: ModelIn | None = None
    tools: list[ToolId] = Field(default_factory=list, max_length=50)
    input_schema: dict[str, Any] | None = None
    test_inputs: list[dict[str, Any]] = Field(default_factory=list, max_length=20)
    visibility: Visibility = "tenant"


class DraftPatch(BaseModel):
    """Fields present replace the stored ones; absent fields are kept."""

    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    instructions: str | None = Field(default=None, max_length=20000)
    model: ModelIn | None = None
    tools: list[ToolId] | None = Field(default=None, max_length=50)
    input_schema: dict[str, Any] | None = None
    test_inputs: list[dict[str, Any]] | None = Field(default=None, max_length=20)
    visibility: Visibility | None = None


class RevertIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: StrictInt = Field(ge=1)


@dataclass(frozen=True, slots=True)
class Services:
    drafts: DraftService
    codec: CursorCodec


def iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _tenant(principal: Principal) -> UUID:
    if principal.tenant_id is None:
        raise ApiError(403, "forbidden", "Select a workspace first.")
    return principal.tenant_id


def _actor(principal: Principal) -> Actor:
    return Actor(principal.user_id, str(principal.role))


@contextmanager
def errors() -> Iterator[None]:
    try:
        yield
    except DraftNotFound as exc:
        raise ApiError(404, "not_found", "Draft not found.") from exc
    except VersionNotFound as exc:
        raise ApiError(404, "not_found", "This draft has no such published version.") from exc
    except PreconditionFailed as exc:
        raise ApiError(
            412,
            "precondition_failed",
            "The draft changed since you read it; reload it and apply your edit again.",
            [{"field": "If-Match", "issue": "stale"}],
        ) from exc
    except InvalidDraft as exc:
        raise ApiError(
            422,
            "validation_failed",
            "The draft is not valid.",
            [problem.as_dict() for problem in exc.problems],
        ) from exc
    except IdempotencyConflict as exc:
        raise ApiError(
            409, "conflict", "This Idempotency-Key was already used for a different request."
        ) from exc
    except RegistryUnavailable as exc:
        raise ApiError(
            503,
            "dependency_unavailable",
            "The registry is unavailable; retry with the same Idempotency-Key.",
            [{"field": "dependency", "issue": "registry"}],
        ) from exc
    except RegistryRejected as exc:
        status, code = {
            403: (403, "forbidden"),
            422: (422, "validation_failed"),
        }.get(exc.status, (409, "conflict"))
        raise ApiError(status, code, "The registry refused this version.", exc.details) from exc


def _required(if_match: str | None) -> frozenset[int] | None:
    if if_match is None:
        raise ApiError(
            428,
            "precondition_failed",
            "Send If-Match with the draft's ETag to edit it.",
            [{"field": "If-Match", "issue": "required"}],
        )
    return parse_if_match(if_match)


def _bad_cursor() -> ApiError:
    return ApiError(400, "bad_request", "The cursor is invalid for this request.")


def draft_body(row: Row[Any], services: Services) -> dict[str, Any]:
    content = row.content
    problems = services.drafts.problems(content)
    return {
        "id": str(row.id),
        "revision": row.revision,
        **{name: content.get(name) for name in FIELDS},
        "agent_id": str(row.agent_id) if row.agent_id else None,
        "latest_version": row.latest_version,
        "created_by": str(row.created_by),
        "updated_by": str(row.updated_by),
        "created_at": iso(row.created_at),
        "updated_at": iso(row.updated_at),
        "validation": {"valid": not problems, "problems": [p.as_dict() for p in problems]},
    }


def summary_body(row: Row[Any], services: Services) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "name": row.content["name"],
        "revision": row.revision,
        "agent_id": str(row.agent_id) if row.agent_id else None,
        "latest_version": row.latest_version,
        "valid": not services.drafts.problems(row.content),
        "updated_at": iso(row.updated_at),
    }


def publication_body(row: Row[Any]) -> dict[str, Any]:
    return {
        "draft_id": str(row.draft_id),
        "draft_revision": row.draft_revision,
        "kind": row.kind,
        "reverted_from": row.reverted_from,
        "agent_id": str(row.agent_id),
        "version": row.version,
        "digest": row.digest,
        "published_by": str(row.published_by),
        "published_at": iso(row.published_at),
    }


def _draft_response(
    row: Row[Any], services: Services, status: int = 200, location: bool = False
) -> JSONResponse:
    headers = {"ETag": etag(row.revision)}
    if location:
        headers["Location"] = f"/api/v1/studio/drafts/{row.id}"
    return JSONResponse(draft_body(row, services), status_code=status, headers=headers)


def build_router(auth: Auth, services: Services) -> APIRouter:
    router = APIRouter()
    drafts = services.drafts
    Reader = Annotated[Principal, Depends(auth.require("studio.draft.read"))]
    Writer = Annotated[Principal, Depends(auth.require("studio.draft.write"))]
    Publisher = Annotated[Principal, Depends(auth.require("studio.draft.publish"))]

    @router.get("/api/v1/studio/options", tags=["studio"])
    async def get_authoring_options(principal: Reader) -> dict[str, Any]:
        return {
            "providers": list(drafts.catalog.providers),
            "local_models": list(LOCAL_MODELS),
            "tools": list(drafts.catalog.tools),
            "parameters": {
                name: {"minimum": low, "maximum": high, "integer": name in INTEGER_PARAMETERS}
                for name, (low, high) in PARAMETER_RANGES.items()
            },
            "visibility": ["private", "restricted", "tenant"],
        }

    @router.get("/api/v1/studio/drafts", tags=["studio"])
    async def list_drafts(
        principal: Reader, cursor: Cursor = None, limit: Limit = 25
    ) -> dict[str, Any]:
        tenant = _tenant(principal)
        binding = {"t": str(tenant)}
        before = None
        if cursor:
            try:
                before = int(services.codec.decode(cursor, kind="drafts", binding=binding)["s"])
            except (InvalidCursor, KeyError, TypeError, ValueError) as exc:
                raise _bad_cursor() from exc
        rows = await drafts.page(tenant, before, limit + 1)
        next_cursor = None
        if len(rows) > limit:
            rows = rows[:limit]
            next_cursor = services.codec.encode(binding | {"k": "drafts", "s": rows[-1].seq})
        return {"items": [summary_body(r, services) for r in rows], "next_cursor": next_cursor}

    @router.post("/api/v1/studio/drafts", status_code=201, tags=["studio"])
    async def create_draft(principal: Writer, body: DraftIn) -> JSONResponse:
        with errors():
            row = await drafts.create(
                _tenant(principal), _actor(principal), body.model_dump(mode="json")
            )
        return _draft_response(row, services, 201, location=True)

    @router.get("/api/v1/studio/drafts/{draft_id}", tags=["studio"])
    async def get_draft(principal: Reader, draft_id: UUID) -> JSONResponse:
        with errors():
            row = await drafts.get(_tenant(principal), draft_id)
        return _draft_response(row, services)

    @router.patch("/api/v1/studio/drafts/{draft_id}", tags=["studio"])
    async def update_draft(
        principal: Writer, draft_id: UUID, body: DraftPatch, if_match: IfMatch = None
    ) -> JSONResponse:
        tenant = _tenant(principal)
        changes = body.model_dump(mode="json", exclude_unset=True)
        nulls = [name for name in NOT_NULL if name in changes and changes[name] is None]
        if nulls:
            raise ApiError(
                422,
                "validation_failed",
                "These fields cannot be null.",
                [{"field": name, "issue": "must_not_be_null"} for name in nulls],
            )
        with errors():
            await drafts.get(tenant, draft_id)
            expected = _required(if_match)
            row = await drafts.update(tenant, _actor(principal), draft_id, expected, changes)
        return _draft_response(row, services)

    @router.post("/api/v1/studio/drafts/{draft_id}/validate", tags=["studio"])
    async def validate_draft(principal: Reader, draft_id: UUID) -> dict[str, Any]:
        with errors():
            row = await drafts.get(_tenant(principal), draft_id)
        problems = drafts.problems(row.content)
        return {
            "revision": row.revision,
            "valid": not problems,
            "problems": [problem.as_dict() for problem in problems],
        }

    @router.post(
        "/api/v1/studio/drafts/{draft_id}/publish",
        status_code=201,
        responses={200: {"description": "Replay of an earlier request with this key."}},
        tags=["studio"],
    )
    async def publish_draft(
        principal: Publisher,
        draft_id: UUID,
        idempotency_key: IdempotencyKey,
        if_match: IfMatch = None,
    ) -> JSONResponse:
        expected = parse_if_match(if_match) if if_match is not None else None
        with errors():
            row, replayed = await drafts.publish(
                _tenant(principal), _actor(principal), draft_id, idempotency_key, expected
            )
        return JSONResponse(publication_body(row), status_code=200 if replayed else 201)

    @router.post(
        "/api/v1/studio/drafts/{draft_id}/revert",
        status_code=201,
        responses={200: {"description": "Replay of an earlier request with this key."}},
        tags=["studio"],
    )
    async def revert_draft(
        principal: Publisher,
        draft_id: UUID,
        body: RevertIn,
        idempotency_key: IdempotencyKey,
        if_match: IfMatch = None,
    ) -> JSONResponse:
        tenant = _tenant(principal)
        with errors():
            await drafts.get(tenant, draft_id)
            expected = _required(if_match)
            row, replayed = await drafts.publish(
                tenant, _actor(principal), draft_id, idempotency_key, expected, body.version
            )
        return JSONResponse(
            publication_body(row),
            status_code=200 if replayed else 201,
            headers={"ETag": etag(row.draft_revision)},
        )

    @router.get("/api/v1/studio/drafts/{draft_id}/versions", tags=["studio"])
    async def list_draft_versions(
        principal: Reader, draft_id: UUID, cursor: Cursor = None, limit: Limit = 25
    ) -> dict[str, Any]:
        tenant = _tenant(principal)
        binding = {"t": str(tenant), "d": str(draft_id)}
        before = None
        if cursor:
            try:
                before = int(services.codec.decode(cursor, kind="versions", binding=binding)["v"])
            except (InvalidCursor, KeyError, TypeError, ValueError) as exc:
                raise _bad_cursor() from exc
        with errors():
            rows = await drafts.versions(tenant, draft_id, before, limit + 1)
        next_cursor = None
        if len(rows) > limit:
            rows = rows[:limit]
            next_cursor = services.codec.encode(binding | {"k": "versions", "v": rows[-1].version})
        return {"items": [publication_body(r) for r in rows], "next_cursor": next_cursor}

    return router
