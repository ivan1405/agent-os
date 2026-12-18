"""Response bodies for contracts/http/runtime/v1/openapi.yaml."""

from decimal import Decimal
from typing import Any

from agentos_runtime.adapters.events import iso
from agentos_runtime.domain.pricing import money
from agentos_runtime.domain.runs import ErrorCode, RunError


def _iso(value: Any) -> str | None:
    return iso(value) if value is not None else None


def summary(row: Any) -> dict[str, Any]:
    latency = None
    if row.started_at is not None and row.finished_at is not None:
        latency = max(int((row.finished_at - row.started_at).total_seconds() * 1000), 0)
    return {
        "id": row.id,
        "agent_id": str(row.agent_id),
        "agent_version": row.agent_version,
        "status": row.status,
        "mode": row.mode,
        "execution": {
            "digest": row.digest,
            "provider": row.provider,
            "model": row.model,
            "simulated": row.simulated,
            "rate_version": row.rate_version,
        },
        "created_by": row.created_by,
        "created_at": iso(row.created_at),
        "started_at": _iso(row.started_at),
        "finished_at": _iso(row.finished_at),
        "latency_ms": latency,
        "error_code": row.error_code,
    }


def usage_summary(rows: list[Any]) -> dict[str, Any]:
    tokens: dict[str, int | None] = {}
    for name in ("input_uncached", "cache_read", "cache_write", "output"):
        values = [getattr(row, name) for row in rows]
        tokens[name] = None if None in values else sum(values)
    reasoning = [row.reasoning for row in rows if row.reasoning is not None]
    if reasoning:
        tokens["reasoning"] = sum(reasoning)
    statuses = {row.pricing_status for row in rows}
    cost: str | None = None
    if not rows:
        status = "unpriced"
    elif statuses == {"priced"}:
        status = "priced"
        cost = money(sum((row.estimated_cost for row in rows), Decimal(0)))
    elif "missing_rate" in statuses:
        status = "missing_rate"
    else:
        status = "unpriced"
    return {
        "tokens": tokens,
        "pricing_status": status,
        "currency": "USD",
        "estimated_cost": cost,
        "usage_ids": [row.usage_id for row in rows],
    }


def step(row: Any) -> dict[str, Any]:
    return {
        "seq": row.seq,
        "kind": row.kind,
        "status": row.status,
        "provider": row.provider,
        "model": row.model,
        "tool_id": row.tool_id,
        "usage_id": row.usage_id,
        "latency_ms": row.latency_ms,
        "started_at": iso(row.started_at),
        "finished_at": _iso(row.finished_at),
    }


def full(row: Any, steps: list[Any], usage: list[Any]) -> dict[str, Any]:
    error = None
    if row.error_code is not None:
        run_error = RunError(ErrorCode(row.error_code), bool(row.error_retryable))
        error = {
            "code": run_error.code.value,
            "message": run_error.message,
            "retryable": run_error.retryable,
        }
    return summary(row) | {
        "input": row.input,
        "output": row.output,
        "error": error,
        "usage": usage_summary(usage),
        "steps": [step(item) for item in steps],
        "tool_call_count": row.tool_call_count,
        "deadline_at": iso(row.deadline_at),
        "cancel_requested": row.cancel_requested_at is not None,
    }


def status_event(row: Any) -> dict[str, Any]:
    return {
        "run_id": row.id,
        "status": row.status,
        "updated_at": iso(row.updated_at),
        "error_code": row.error_code,
    }
