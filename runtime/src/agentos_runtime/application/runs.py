"""Starting, reading and cancelling runs on the request path."""

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from jsonschema import Draft202012Validator
from sqlalchemy import Row

from agentos_runtime.adapters.store import DuplicateIdempotencyKey, NewRun, RunStore
from agentos_runtime.application.access import authorize_launch
from agentos_runtime.application.ports import Actor, ApprovalRequirements, Governance, Registry
from agentos_runtime.domain.pricing import RateCard
from agentos_runtime.domain.runs import new_run_id

MAX_INPUT_BYTES = 64 * 1024


class IdempotencyConflict(Exception):
    pass


class InputInvalid(Exception):
    def __init__(self, details: list[dict[str, str]]) -> None:
        super().__init__("input does not match the version's input_schema")
        self.details = details


@dataclass(frozen=True, slots=True)
class Caller:
    tenant_id: UUID
    actor: Actor
    caller: str
    correlation_id: str | None


def utcnow() -> datetime:
    return datetime.now(UTC)


def request_hash(agent_id: UUID, version: int, payload: dict[str, Any], mode: str) -> str:
    canonical = json.dumps(
        {"agent_id": str(agent_id), "agent_version": version, "input": payload, "mode": mode},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def validate_input(schema: dict[str, Any], payload: dict[str, Any]) -> None:
    if len(json.dumps(payload, separators=(",", ":")).encode()) > MAX_INPUT_BYTES:
        raise InputInvalid([{"field": "input", "issue": "too_large"}])
    errors = sorted(Draft202012Validator(schema).iter_errors(payload), key=lambda e: list(e.path))
    if errors:
        raise InputInvalid(
            [
                {
                    "field": "input" + "".join(f".{part}" for part in error.path),
                    "issue": str(error.validator),
                }
                for error in errors[:20]
            ]
        )


class RunService:
    def __init__(
        self,
        store: RunStore,
        registry: Registry,
        requirements: ApprovalRequirements,
        governance: Governance,
        rates: RateCard,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self._store = store
        self._registry = registry
        self._requirements = requirements
        self._governance = governance
        self._rates = rates
        self._clock = clock

    async def create(
        self,
        who: Caller,
        *,
        agent_id: UUID,
        version: int,
        payload: dict[str, Any],
        mode: str,
        idempotency_key: str | None,
    ) -> tuple[Row[Any], bool]:
        """Returns (run, replayed). A replay never re-checks or re-queues anything."""
        digest = request_hash(agent_id, version, payload, mode)
        if idempotency_key is not None:
            existing = await self._store.find_by_key(who.tenant_id, who.caller, idempotency_key)
            if existing is not None:
                return self._replay(existing, digest)
        published = await authorize_launch(
            self._registry,
            self._requirements,
            self._governance,
            tenant_id=who.tenant_id,
            agent_id=agent_id,
            version=version,
            actor=who.actor,
        )
        definition = published.definition
        validate_input(definition.input_schema, payload)
        now = self._clock()
        new = NewRun(
            id=new_run_id(),
            tenant_id=who.tenant_id,
            agent_id=agent_id,
            agent_version=version,
            digest=published.digest,
            definition=published.raw_definition,
            mode=mode,
            created_by=who.caller if who.actor.user_id is None else str(who.actor.user_id),
            actor_role=who.actor.role,
            caller=who.caller,
            idempotency_key=idempotency_key,
            request_hash=digest,
            input=payload,
            provider=definition.provider,
            model=definition.model,
            simulated=definition.provider == "local",
            rate_version=self._rates.version
            if self._rates.has_rate(definition.provider, definition.model)
            else None,
            deadline_at=now + timedelta(milliseconds=definition.limits.timeout_ms),
            correlation_id=who.correlation_id,
            created_at=now,
        )
        try:
            return await self._store.insert(new), False
        except DuplicateIdempotencyKey:
            assert idempotency_key is not None
            existing = await self._store.find_by_key(who.tenant_id, who.caller, idempotency_key)
            if existing is None:
                raise
            return self._replay(existing, digest)

    @staticmethod
    def _replay(existing: Row[Any], digest: str) -> tuple[Row[Any], bool]:
        if existing.request_hash != digest:
            raise IdempotencyConflict()
        return existing, True

    async def cancel(self, tenant_id: UUID, run_id: str) -> Row[Any] | None:
        return await self._store.request_cancel(tenant_id, run_id, self._clock())
