"""Event payloads. The usage export returns exactly the `data` of usage.recorded.v1."""

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from agentos_messaging import EventEnvelope

from agentos_runtime.domain.pricing import CATEGORIES, money

PRODUCER = "runtime"


def iso(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


def usage_data(row: Any, initiated_by: str | None = None) -> dict[str, Any]:
    """`usage.recorded.v1` 1.1 data: unreported categories are null and listed as missing.
    `initiated_by` is the user id that started the run (null for service callers)."""
    tokens: dict[str, int | None] = {name: getattr(row, name) for name in CATEGORIES}
    if row.reasoning is not None:
        tokens["reasoning"] = row.reasoning
    cost: Decimal | None = row.estimated_cost
    return {
        "usage_id": row.usage_id,
        "source": {
            "kind": "native",
            "run_id": row.run_id,
            "session_id": None,
            "agent_id": str(row.agent_id),
            "agent_version": row.agent_version,
            "simulated": row.simulated,
            **({"initiated_by": initiated_by} if initiated_by else {}),
        },
        "occurred_at": iso(row.occurred_at),
        "provider": row.provider,
        "model": row.model,
        "tokens": tokens,
        "missing_categories": [name for name in CATEGORIES if tokens[name] is None],
        "pricing": {
            "status": row.pricing_status,
            "currency": row.currency,
            "rate_version": row.rate_version,
            "estimated_cost": money(cost) if cost is not None else None,
        },
    }


def run_initiator(created_by: str) -> str | None:
    """The user id that created a run; service callers are not people."""
    try:
        return str(UUID(created_by))
    except ValueError:
        return None


def usage_recorded(
    row: Any, correlation_id: str | None, initiated_by: str | None = None
) -> EventEnvelope:
    return EventEnvelope.new(
        "usage.recorded.v1",
        producer=PRODUCER,
        tenant_id=row.tenant_id,
        event_id=row.event_id,
        occurred_at=row.recorded_at,
        correlation_id=correlation_id,
        data=usage_data(row, initiated_by),
    )


def run_completed(
    run: Any, *, finished_at: datetime, usage_ids: list[str], event_id: UUID | None = None
) -> EventEnvelope:
    return EventEnvelope.new(
        "run.completed.v1",
        producer=PRODUCER,
        tenant_id=run.tenant_id,
        event_id=event_id,
        occurred_at=finished_at,
        correlation_id=run.correlation_id,
        data={
            "run_id": run.id,
            "agent_id": str(run.agent_id),
            "agent_version": run.agent_version,
            "status": run.status,
            "mode": run.mode,
            "started_at": iso(run.started_at or run.created_at),
            "finished_at": iso(finished_at),
            "tool_call_count": run.tool_call_count,
            "usage_ids": usage_ids,
            "error_code": run.error_code,
        },
    )
