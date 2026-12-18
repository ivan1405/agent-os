import asyncio
import json
import re
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from agentos_auth import Auth, EntitlementClient, Principal
from agentos_service_kit import ApiError, current_correlation_id
from fastapi import APIRouter, Depends, Header, Query
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from agentos_runtime.adapters.events import iso
from agentos_runtime.adapters.store import RunStore
from agentos_runtime.api import present
from agentos_runtime.application.cursors import CursorCodec, InvalidCursor
from agentos_runtime.application.ports import (
    Actor,
    AgentNotFound,
    DependencyUnavailable,
    LaunchDenied,
)
from agentos_runtime.application.runs import Caller, IdempotencyConflict, InputInvalid, RunService
from agentos_runtime.application.tools import BUILTIN_TOOLS
from agentos_runtime.application.usage_export import ExportPage, UsageExporter
from agentos_runtime.config import ENTITLEMENT
from agentos_runtime.domain.runs import RunStatus

RUN_ID = re.compile(r"^run_[0-9a-f]{32}$")
KEY_PATTERN = r"^[A-Za-z0-9._:-]+$"
RUN_CALLERS = {"distribution": "mcp", "evaluations": "evaluation"}
EXECUTION_CALLERS = frozenset({"evaluations"})
RETRYABLE_FAILURES = frozenset(
    {"provider_unavailable", "provider_rate_limited", "dependency_unavailable"}
)
USAGE_CALLERS = frozenset({"finops", "observability"})
SinceBoundary = Annotated[str | None, Query(pattern=r"^[0-9]{1,19}$")]
ExportCursor = Annotated[str | None, Query(max_length=1024)]
Version = Annotated[StrictInt, Field(ge=1, description="Exact version; there is no 'latest'.")]


class RunCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    agent_id: UUID
    agent_version: Version
    input: dict[str, Any]
    mode: Literal["playground", "api"] = "api"


class OnBehalfOf(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user_id: UUID
    role: Literal["viewer", "builder", "admin"]


class InternalRunCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tenant_id: UUID
    on_behalf_of: OnBehalfOf
    agent_id: UUID
    agent_version: Version
    input: dict[str, Any]


class ExecutionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tenant_id: UUID
    agent_id: UUID
    agent_version: Version
    input: dict[str, Any]
    purpose: Literal["evaluation"]


@dataclass(frozen=True, slots=True)
class Services:
    store: RunStore
    runs: RunService
    exporter: UsageExporter
    codec: CursorCodec
    entitlements: EntitlementClient
    sse_poll_seconds: float = 0.5
    sse_keepalive_seconds: float = 15.0
    execution_grace_seconds: float = 5.0


@contextmanager
def launch_errors() -> Iterator[None]:
    try:
        yield
    except LaunchDenied as exc:
        details = [{"field": "agent_version", "issue": exc.reason}]
        if exc.detail:
            details.append({"field": "approval", "issue": exc.detail})
        raise ApiError(403, "forbidden", "You cannot launch this agent version.", details) from exc
    except AgentNotFound as exc:
        raise ApiError(404, "not_found", "Agent version not found.") from exc
    except DependencyUnavailable as exc:
        raise ApiError(
            503,
            "dependency_unavailable",
            "A required service is unavailable; the run was not started.",
            [{"field": "dependency", "issue": exc.dependency}],
        ) from exc
    except IdempotencyConflict as exc:
        raise ApiError(
            409, "conflict", "This Idempotency-Key was already used for a different request."
        ) from exc
    except InputInvalid as exc:
        raise ApiError(
            422, "validation_failed", "Input does not match the agent's input schema.", exc.details
        ) from exc


def _tenant(principal: Principal) -> UUID:
    if principal.tenant_id is None:
        raise ApiError(403, "forbidden", "Select a workspace first.")
    return principal.tenant_id


def _not_found() -> ApiError:
    return ApiError(404, "not_found", "Run not found.")


def _sees_all(principal: Principal) -> bool:
    return principal.role in ("builder", "admin")


def _bad_cursor() -> ApiError:
    return ApiError(400, "bad_request", "The cursor is invalid for this request.")


def _export_body(page: ExportPage) -> dict[str, Any]:
    """`UsagePage`: runtime is the only source of native usage and never purges it."""
    return {
        "items": page.items,
        "next_cursor": page.next_cursor,
        "snapshot": {"boundary": str(page.boundary), "as_of": page.as_of},
        "coverage": {"complete": True, "sources": []},
    }


def build_router(auth: Auth, services: Services) -> APIRouter:
    router = APIRouter()
    store = services.store

    async def visible_run(principal: Principal, run_id: str) -> Any:
        if not RUN_ID.match(run_id):
            raise _not_found()
        row = await store.get(_tenant(principal), run_id)
        if row is None or not (_sees_all(principal) or row.created_by == principal.subject):
            raise _not_found()
        return row

    async def run_body(row: Any) -> dict[str, Any]:
        steps, usage = await store.details(row.id)
        return present.full(row, steps, usage)

    @router.post(
        "/api/v1/runtime/runs",
        tags=["runs"],
        status_code=202,
        responses={
            200: {"description": "Replay of an earlier request with the same Idempotency-Key"}
        },
    )
    async def create_run(
        body: RunCreateIn,
        principal: Annotated[Principal, Depends(auth.require("runtime.run.create"))],
        idempotency_key: Annotated[
            str | None, Header(alias="Idempotency-Key", max_length=128, pattern=KEY_PATTERN)
        ] = None,
    ) -> JSONResponse:
        caller = Caller(
            tenant_id=_tenant(principal),
            actor=Actor(principal.user_id, principal.role or "viewer"),
            caller=f"user:{principal.subject}",
            correlation_id=current_correlation_id(),
        )
        with launch_errors():
            row, replayed = await services.runs.create(
                caller,
                agent_id=body.agent_id,
                version=body.agent_version,
                payload=body.input,
                mode=body.mode,
                idempotency_key=idempotency_key,
            )
        return JSONResponse(
            await run_body(row),
            status_code=200 if replayed else 202,
            headers={"Location": f"/api/v1/runtime/runs/{row.id}"},
        )

    @router.get("/api/v1/runtime/runs", tags=["runs"])
    async def list_runs(
        principal: Annotated[Principal, Depends(auth.require("runtime.run.read"))],
        agent_id: UUID | None = None,
        agent_version: Annotated[int | None, Query(ge=1)] = None,
        status: RunStatus | None = None,
        cursor: Annotated[str | None, Query(max_length=512)] = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 25,
    ) -> dict[str, Any]:
        tenant = _tenant(principal)
        binding = {"t": str(tenant)}
        before = None
        if cursor:
            try:
                payload = services.codec.decode(cursor, kind="runs", binding=binding)
                before = (datetime.fromisoformat(payload["c"]), str(payload["i"]))
            except (InvalidCursor, KeyError, ValueError) as exc:
                raise _bad_cursor() from exc
        rows = await store.list_runs(
            tenant,
            created_by=None if _sees_all(principal) else principal.subject,
            agent_id=agent_id,
            agent_version=agent_version,
            status=status.value if status else None,
            before=before,
            limit=limit + 1,
        )
        next_cursor = None
        if len(rows) > limit:
            rows = rows[:limit]
            last = rows[-1]
            next_cursor = services.codec.encode(
                binding | {"k": "runs", "c": last.created_at.isoformat(), "i": last.id}
            )
        return {"items": [present.summary(row) for row in rows], "next_cursor": next_cursor}

    @router.get("/api/v1/runtime/runs/{run_id}", tags=["runs"])
    async def get_run(
        run_id: str,
        principal: Annotated[Principal, Depends(auth.require("runtime.run.read"))],
    ) -> dict[str, Any]:
        return await run_body(await visible_run(principal, run_id))

    @router.post("/api/v1/runtime/runs/{run_id}/cancel", tags=["runs"], status_code=202)
    async def cancel_run(
        run_id: str,
        principal: Annotated[Principal, Depends(auth.require("runtime.run.cancel"))],
    ) -> dict[str, Any]:
        row = await visible_run(principal, run_id)
        cancelled = await services.runs.cancel(row.tenant_id, row.id)
        return await run_body(cancelled or row)

    @router.get("/api/v1/runtime/runs/{run_id}/events", tags=["runs"])
    async def run_events(
        run_id: str,
        principal: Annotated[Principal, Depends(auth.require("runtime.run.read"))],
    ) -> StreamingResponse:
        row = await visible_run(principal, run_id)
        return StreamingResponse(
            _status_stream(services, row.tenant_id, row.id),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    @router.get("/api/v1/runtime/tools", tags=["tools"])
    async def list_tools(
        _: Annotated[Principal, Depends(auth.require("runtime.run.read"))],
    ) -> dict[str, Any]:
        return {
            "items": [
                {
                    "id": tool.id,
                    "name": tool.name,
                    "description": tool.description,
                    "input_schema": tool.input_schema,
                    "timeout_ms": tool.timeout_ms,
                    "max_results": tool.max_results,
                    "data": "synthetic_seed",
                }
                for tool in BUILTIN_TOOLS.values()
            ]
        }

    async def export(
        tenant: UUID,
        occurred_from: datetime | None,
        occurred_to: datetime | None,
        since_boundary: str | None,
        cursor: str | None,
        limit: int,
    ) -> dict[str, Any]:
        for bound in (occurred_from, occurred_to):
            if bound is not None and bound.tzinfo is None:
                raise ApiError(400, "bad_request", "Time bounds must include a UTC offset.")
        try:
            page = await services.exporter.page(
                tenant,
                occurred_from=occurred_from,
                occurred_to=occurred_to,
                since_boundary=int(since_boundary) if since_boundary else None,
                cursor=cursor,
                limit=limit,
            )
        except (InvalidCursor, KeyError, ValueError) as exc:
            raise _bad_cursor() from exc
        return _export_body(page)

    @router.get("/api/v1/runtime/usage", tags=["usage"])
    async def export_usage(
        principal: Annotated[Principal, Depends(auth.require("runtime.usage.read"))],
        occurred_from: datetime | None = None,
        occurred_to: datetime | None = None,
        since_boundary: SinceBoundary = None,
        cursor: ExportCursor = None,
        limit: Annotated[int, Query(ge=1, le=1000)] = 200,
    ) -> dict[str, Any]:
        tenant = _tenant(principal)
        return await export(tenant, occurred_from, occurred_to, since_boundary, cursor, limit)

    @router.get("/internal/v1/tenants/{tenant_id}/usage", tags=["internal"])
    async def export_usage_for_service(
        _: Annotated[Principal, Depends(auth.require_service(USAGE_CALLERS))],
        tenant_id: UUID,
        occurred_from: datetime | None = None,
        occurred_to: datetime | None = None,
        since_boundary: SinceBoundary = None,
        cursor: ExportCursor = None,
        limit: Annotated[int, Query(ge=1, le=1000)] = 200,
    ) -> dict[str, Any]:
        await services.entitlements.require(tenant_id, ENTITLEMENT)
        return await export(tenant_id, occurred_from, occurred_to, since_boundary, cursor, limit)

    @router.post(
        "/internal/v1/runs",
        tags=["internal"],
        status_code=202,
        responses={
            200: {"description": "Replay of an earlier request with the same Idempotency-Key"}
        },
    )
    async def create_run_for_service(
        body: InternalRunCreateIn,
        principal: Annotated[Principal, Depends(auth.require_service(RUN_CALLERS))],
        idempotency_key: Annotated[
            str, Header(alias="Idempotency-Key", max_length=128, pattern=KEY_PATTERN)
        ],
    ) -> JSONResponse:
        await services.entitlements.require(body.tenant_id, ENTITLEMENT)
        service = principal.service_id
        caller = Caller(
            tenant_id=body.tenant_id,
            actor=Actor(body.on_behalf_of.user_id, body.on_behalf_of.role, service),
            caller=f"service:{service}",
            correlation_id=current_correlation_id(),
        )
        with launch_errors():
            row, replayed = await services.runs.create(
                caller,
                agent_id=body.agent_id,
                version=body.agent_version,
                payload=body.input,
                mode=RUN_CALLERS[service],
                idempotency_key=idempotency_key,
            )
        return JSONResponse(await run_body(row), status_code=200 if replayed else 202)

    @router.post("/internal/v1/executions", tags=["internal"])
    async def execute_for_service(
        body: ExecutionIn,
        principal: Annotated[Principal, Depends(auth.require_service(EXECUTION_CALLERS))],
        idempotency_key: Annotated[
            str | None, Header(alias="Idempotency-Key", max_length=128, pattern=KEY_PATTERN)
        ] = None,
    ) -> dict[str, Any]:
        await services.entitlements.require(body.tenant_id, ENTITLEMENT)
        service = principal.service_id
        caller = Caller(
            tenant_id=body.tenant_id,
            actor=Actor(None, "service", service),
            caller=f"service:{service}",
            correlation_id=current_correlation_id(),
        )
        with launch_errors():
            row, _ = await services.runs.create(
                caller,
                agent_id=body.agent_id,
                version=body.agent_version,
                payload=body.input,
                mode=body.purpose,
                idempotency_key=idempotency_key,
            )
        finished = await _finished(services, row)
        result = await run_body(finished)
        error = result.get("error") or {}
        if result["status"] == RunStatus.SUCCEEDED:
            return {**result, "output": (result.get("output") or {}).get("text")}
        if error.get("code") in RETRYABLE_FAILURES:
            raise ApiError(
                503,
                "dependency_unavailable",
                "The model provider is unavailable; try again later.",
                [{"field": "run", "issue": error["code"]}],
            )
        raise ApiError(
            409,
            "conflict",
            "The run finished without output.",
            [{"field": "run", "issue": str(error.get("code") or result["status"])}],
        )

    @router.get("/internal/v1/runs/{run_id}", tags=["internal"])
    async def get_run_for_service(
        run_id: str,
        tenant_id: UUID,
        principal: Annotated[Principal, Depends(auth.require_service(RUN_CALLERS))],
    ) -> dict[str, Any]:
        if not RUN_ID.match(run_id):
            raise _not_found()
        row = await store.get(tenant_id, run_id)
        if row is None or row.caller != f"service:{principal.service_id}":
            raise _not_found()
        return await run_body(row)

    return router


async def _finished(services: Services, row: Any) -> Any:
    """Waits for the worker to finish a run (synchronous executions); 504 past its deadline."""
    remaining = (row.deadline_at - datetime.now(row.deadline_at.tzinfo)).total_seconds()
    try:
        async with asyncio.timeout(max(remaining, 0) + services.execution_grace_seconds):
            while True:
                status = await services.store.status(row.tenant_id, row.id)
                if status is not None and RunStatus(status.status).terminal:
                    return await services.store.get(row.tenant_id, row.id)
                await asyncio.sleep(services.sse_poll_seconds)
    except TimeoutError as exc:
        raise ApiError(
            504,
            "dependency_unavailable",
            "The run did not finish in time.",
            [{"field": "run_id", "issue": "not_finished"}],
        ) from exc


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"


async def _status_stream(services: Services, tenant_id: UUID, run_id: str) -> AsyncIterator[str]:
    last: tuple[str, str] | None = None
    last_sent = time.monotonic()
    while True:
        row = await services.store.status(tenant_id, run_id)
        if row is None:
            return
        body = present.status_event(row)
        state = (row.status, iso(row.updated_at))
        if state != last:
            yield _sse("status", body)
            last, last_sent = state, time.monotonic()
        if RunStatus(row.status).terminal:
            yield _sse("end", body)
            return
        if time.monotonic() - last_sent >= services.sse_keepalive_seconds:
            yield ": keepalive\n\n"
            last_sent = time.monotonic()
        await asyncio.sleep(services.sse_poll_seconds)
