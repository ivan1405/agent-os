"""Executes queued runs. One provider request per dispatched step, never re-sent.

Safety rules:
- A model step is committed as `dispatched` before the provider is called. A worker that finds
  a `dispatched` step (crash, lease expiry) marks it `unknown` and fails the run with
  `provider_outcome_unknown`; it never calls the provider again for that run.
- Failures where the provider may have processed the request are never retried.
- Only built-in tools approved by the exact version run, with schema-checked arguments, a
  result cap and a time limit. Uploaded code is never executed.
"""

import asyncio
import json
import logging
import time
from collections.abc import Callable
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Row

from agentos_runtime.adapters.store import Finish, LeaseLost, RunStore, UsageFact
from agentos_runtime.application.access import authorize_launch
from agentos_runtime.application.ports import (
    Actor,
    AgentNotFound,
    ApprovalRequirements,
    DependencyUnavailable,
    Governance,
    LaunchDenied,
    Licensing,
    ModelCall,
    ModelFailure,
    ModelGateway,
    ModelResult,
    Registry,
)
from agentos_runtime.application.runs import utcnow
from agentos_runtime.application.tools import BUILTIN_TOOLS, BuiltinTool, ToolArgumentsError
from agentos_runtime.domain.definition import AgentDefinition
from agentos_runtime.domain.pricing import UNREPORTED, RateCard
from agentos_runtime.domain.runs import ErrorCode, RunError, RunStatus, usage_id_for

_log = logging.getLogger("agentos.runtime.executor")
RUNTIME_ENTITLEMENT = "runtime"
HARD_STOP_GRACE_SECONDS = 5.0


class _Cancelled:
    pass


class _HardTimeout:
    pass


def render_input(payload: dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, ensure_ascii=False)


class Executor:
    def __init__(
        self,
        store: RunStore,
        gateway: ModelGateway,
        registry: Registry,
        requirements: ApprovalRequirements,
        governance: Governance,
        licensing: Licensing,
        rates: RateCard,
        *,
        worker_id: str,
        clock: Callable[[], datetime] = utcnow,
        poll_seconds: float = 0.25,
    ) -> None:
        self._store = store
        self._gateway = gateway
        self._registry = registry
        self._requirements = requirements
        self._governance = governance
        self._licensing = licensing
        self._rates = rates
        self._worker = worker_id
        self._clock = clock
        self._poll = poll_seconds

    async def run_once(self) -> bool:
        run = await self._store.claim(self._worker, self._clock())
        if run is None:
            return False
        try:
            await self._execute(run)
        except LeaseLost:
            _log.warning("run lease lost", extra={"fields": {"run_id": run.id}})
        except Exception:
            _log.exception("run failed unexpectedly", extra={"fields": {"run_id": run.id}})
            await self._finish(run, RunStatus.FAILED, RunError(ErrorCode.INTERNAL_ERROR))
        return True

    async def _finish(
        self,
        run: Row[Any],
        status: RunStatus,
        error: RunError | None = None,
        output: dict[str, Any] | None = None,
    ) -> None:
        await self._store.finish(run.id, self._worker, Finish(status, output, error), self._clock())
        _log.info(
            "run finished",
            extra={
                "fields": {
                    "run_id": run.id,
                    "status": status.value,
                    "error_code": error.code.value if error else None,
                }
            },
        )

    async def _execute(self, run: Row[Any]) -> None:
        steps, _ = await self._store.details(run.id)
        dangling = [step for step in steps if step.status == "dispatched"]
        if dangling:
            for step in dangling:
                await self._store.resolve_step(
                    run.id, step.seq, "unknown", ErrorCode.PROVIDER_OUTCOME_UNKNOWN, self._clock()
                )
            await self._fail_unknown(run)
            return
        if run.cancel_requested_at is not None:
            await self._finish(run, RunStatus.CANCELLED, RunError(ErrorCode.CANCELLED))
            return
        if self._clock() >= run.deadline_at:
            await self._finish(run, RunStatus.TIMED_OUT, RunError(ErrorCode.TIMED_OUT))
            return
        if not await self._still_allowed(run, first_start=not steps):
            return
        await self._loop(run, steps)

    async def _fail_unknown(self, run: Row[Any]) -> None:
        if self._clock() >= run.deadline_at:
            await self._finish(run, RunStatus.TIMED_OUT, RunError(ErrorCode.TIMED_OUT))
        else:
            await self._finish(run, RunStatus.FAILED, RunError(ErrorCode.PROVIDER_OUTCOME_UNKNOWN))

    async def _still_allowed(self, run: Row[Any], *, first_start: bool) -> bool:
        """License is checked for every execution; access and approval again before the first
        step so a withdrawal between queueing and start is honoured."""
        try:
            if not await self._licensing.active(run.tenant_id, RUNTIME_ENTITLEMENT):
                await self._finish(run, RunStatus.FAILED, RunError(ErrorCode.LICENSE_REVOKED))
                return False
            if first_start:
                published = await authorize_launch(
                    self._registry,
                    self._requirements,
                    self._governance,
                    tenant_id=run.tenant_id,
                    agent_id=run.agent_id,
                    version=run.agent_version,
                    actor=_actor(run),
                )
                if published.digest != run.digest:
                    raise LaunchDenied("access_denied")
        except (LaunchDenied, AgentNotFound):
            await self._finish(run, RunStatus.FAILED, RunError(ErrorCode.ACCESS_DENIED))
            return False
        except DependencyUnavailable:
            await self._finish(
                run, RunStatus.FAILED, RunError(ErrorCode.DEPENDENCY_UNAVAILABLE, retryable=True)
            )
            return False
        return True

    async def _loop(self, run: Row[Any], steps: list[Row[Any]]) -> None:
        definition = AgentDefinition.parse(run.definition)
        tools = {
            BUILTIN_TOOLS[tool_id].function_name: BUILTIN_TOOLS[tool_id]
            for tool_id in definition.tools
            if tool_id in BUILTIN_TOOLS
        }
        transcript: list[dict[str, Any]] = list(run.transcript) or [
            {"role": "user", "text": render_input(run.input)}
        ]
        seq = max((step.seq for step in steps), default=0) + 1
        model_steps = sum(1 for step in steps if step.kind == "model")
        tool_calls = run.tool_call_count
        while True:
            if model_steps >= definition.limits.max_steps:
                await self._finish(run, RunStatus.FAILED, RunError(ErrorCode.LIMIT_EXCEEDED))
                return
            if await self._store.cancel_requested(run.id):
                await self._finish(run, RunStatus.CANCELLED, RunError(ErrorCode.CANCELLED))
                return
            remaining_ms = int((run.deadline_at - self._clock()).total_seconds() * 1000)
            if remaining_ms < 100:
                await self._finish(run, RunStatus.TIMED_OUT, RunError(ErrorCode.TIMED_OUT))
                return
            await self._store.dispatch_model_step(run, self._worker, seq, self._clock())
            call = ModelCall(
                tenant_id=run.tenant_id,
                request_id=f"{run.id}:{seq}",
                provider=definition.provider,
                model=definition.model,
                instructions=definition.instructions,
                messages=transcript,
                tools=[
                    {
                        "name": tool.function_name,
                        "description": tool.description,
                        "input_schema": tool.input_schema,
                    }
                    for tool in tools.values()
                ],
                max_output_tokens=definition.limits.max_output_tokens,
                timeout_ms=remaining_ms,
            )
            outcome = await self._call(run, call)
            model_steps += 1
            if not isinstance(outcome, ModelResult):
                await self._model_failed(run, seq, outcome)
                return
            assistant: dict[str, Any] = {"role": "assistant", "text": outcome.text}
            if outcome.tool_calls:
                assistant["tool_calls"] = [
                    {"call_id": c.call_id, "name": c.name, "arguments": c.arguments}
                    for c in outcome.tool_calls
                ]
            transcript = [*transcript, assistant]
            finish = None
            if not outcome.tool_calls:
                finish = Finish(RunStatus.SUCCEEDED, output={"text": outcome.text or ""})
            await self._store.record_model_result(
                run,
                self._worker,
                seq,
                self._usage(run, seq, definition, outcome),
                latency_ms=outcome.latency_ms,
                transcript=transcript,
                now=self._clock(),
                finish=finish,
            )
            if finish is not None:
                _log.info(
                    "run finished", extra={"fields": {"run_id": run.id, "status": "succeeded"}}
                )
                return
            seq += 1
            for tool_call in outcome.tool_calls:
                tool = tools.get(tool_call.name)
                if tool is None:
                    await self._tool_failed(
                        run,
                        seq,
                        tool_call.name,
                        transcript,
                        tool_calls,
                        ErrorCode.TOOL_NOT_PERMITTED,
                    )
                    return
                if tool_calls >= definition.limits.max_tool_calls:
                    await self._finish(run, RunStatus.FAILED, RunError(ErrorCode.LIMIT_EXCEEDED))
                    return
                result = await self._run_tool(run, tool, tool_call.arguments)
                tool_calls += 1
                if result is None:
                    await self._tool_failed(
                        run, seq, tool.id, transcript, tool_calls, ErrorCode.TOOL_FAILED
                    )
                    return
                payload, started, latency_ms = result
                transcript = [
                    *transcript,
                    {
                        "role": "tool",
                        "tool_call_id": tool_call.call_id,
                        "text": json.dumps(payload, sort_keys=True),
                        "is_error": False,
                    },
                ]
                await self._store.record_tool_step(
                    run,
                    self._worker,
                    seq,
                    tool_id=tool.id,
                    status="completed",
                    error_code=None,
                    latency_ms=latency_ms,
                    started_at=started,
                    transcript=transcript,
                    tool_call_count=tool_calls,
                    now=self._clock(),
                )
                seq += 1

    async def _call(
        self, run: Row[Any], call: ModelCall
    ) -> ModelResult | ModelFailure | _Cancelled | _HardTimeout:
        task = asyncio.create_task(self._gateway.complete(call))
        try:
            while True:
                done, _ = await asyncio.wait({task}, timeout=self._poll)
                if done:
                    try:
                        return task.result()
                    except ModelFailure as failure:
                        return failure
                if await self._store.cancel_requested(run.id):
                    return _Cancelled()
                overdue = (self._clock() - run.deadline_at).total_seconds()
                if overdue > HARD_STOP_GRACE_SECONDS:
                    return _HardTimeout()
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    async def _model_failed(
        self, run: Row[Any], seq: int, outcome: ModelFailure | _Cancelled | _HardTimeout
    ) -> None:
        now = self._clock()
        if isinstance(outcome, _Cancelled):
            await self._store.resolve_step(run.id, seq, "unknown", ErrorCode.CANCELLED, now)
            await self._finish(run, RunStatus.CANCELLED, RunError(ErrorCode.CANCELLED))
            return
        if isinstance(outcome, _HardTimeout):
            await self._store.resolve_step(run.id, seq, "unknown", ErrorCode.TIMED_OUT, now)
            await self._finish(run, RunStatus.TIMED_OUT, RunError(ErrorCode.TIMED_OUT))
            return
        status = "failed" if outcome.processed is False else "unknown"
        await self._store.resolve_step(run.id, seq, status, outcome.code, now)
        if outcome.processed is None and now >= run.deadline_at:
            await self._finish(run, RunStatus.TIMED_OUT, RunError(ErrorCode.TIMED_OUT))
            return
        await self._finish(run, RunStatus.FAILED, RunError(outcome.code, outcome.retryable))

    def _usage(
        self, run: Row[Any], seq: int, definition: AgentDefinition, result: ModelResult
    ) -> UsageFact:
        tokens = result.tokens
        priced_model = (
            result.model
            if self._rates.has_rate(result.provider, result.model)
            else definition.model
        )
        pricing = self._rates.price(result.provider, priced_model, tokens)
        return UsageFact(
            usage_id=usage_id_for(run.id, seq),
            provider=result.provider,
            model=result.model,
            simulated=result.simulated,
            tokens=tokens or UNREPORTED,
            pricing=pricing,
        )

    async def _run_tool(
        self, run: Row[Any], tool: BuiltinTool, arguments: dict[str, Any]
    ) -> tuple[dict[str, Any], datetime, int] | None:
        started = self._clock()
        remaining = (run.deadline_at - started).total_seconds()
        limit = min(tool.timeout_ms / 1000, max(remaining, 0.0))
        began = time.monotonic()
        try:
            payload = await asyncio.wait_for(tool.run(arguments), timeout=limit)
        except (ToolArgumentsError, TimeoutError):
            return None
        return payload, started, int((time.monotonic() - began) * 1000)

    async def _tool_failed(
        self,
        run: Row[Any],
        seq: int,
        tool_id: str,
        transcript: list[dict[str, Any]],
        tool_calls: int,
        code: ErrorCode,
    ) -> None:
        now = self._clock()
        await self._store.record_tool_step(
            run,
            self._worker,
            seq,
            tool_id=tool_id[:64],
            status="failed",
            error_code=code.value,
            latency_ms=0,
            started_at=now,
            transcript=transcript,
            tool_call_count=tool_calls,
            now=now,
        )
        await self._finish(run, RunStatus.FAILED, RunError(code))


def _actor(run: Row[Any]) -> Actor:
    kind, _, name = run.caller.partition(":")
    service = name if kind == "service" else None
    user = None if run.created_by.startswith("service:") else UUID(run.created_by)
    return Actor(user, run.actor_role, service)
