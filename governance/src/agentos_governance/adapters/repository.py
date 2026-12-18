"""SQLAlchemy Core queries. Every query filters by tenant_id."""

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Row, Select, insert, select, tuple_, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncConnection

from agentos_governance.adapters.tables import (
    agent_versions,
    approvals,
    audit_events,
    evaluation_results,
    policies,
)
from agentos_governance.domain.model import (
    Approval,
    ApprovalStatus,
    EvaluationEvidence,
    GovernedAction,
    Policy,
    PublishedVersion,
)

Keyset = tuple[datetime, UUID]


def policy_from_row(row: Row[Any]) -> Policy:
    return Policy(
        id=row.id,
        tenant_id=row.tenant_id,
        name=row.name,
        action=GovernedAction(row.action),
        scope=row.scope,
        require_passing_evaluation=row.require_passing_evaluation,
        evaluation_suite_id=row.evaluation_suite_id,
        enabled=row.enabled,
        revision=row.revision,
        created_by=row.created_by,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def approval_from_row(row: Row[Any]) -> Approval:
    evaluation = None
    if row.evaluation_id is not None:
        evaluation = EvaluationEvidence(
            evaluation_id=row.evaluation_id,
            suite_id=row.evaluation_suite_id,
            outcome=row.evaluation_outcome,
            passed=row.evaluation_passed,
            failed=row.evaluation_failed,
            occurred_at=row.evaluation_occurred_at,
        )
    return Approval(
        id=row.id,
        tenant_id=row.tenant_id,
        agent_id=row.agent_id,
        agent_version=row.agent_version,
        digest=row.digest,
        action=GovernedAction(row.action),
        scope=row.scope,
        status=ApprovalStatus(row.status),
        justification=row.justification,
        requested_by=row.requested_by,
        requested_at=row.requested_at,
        decided_by=row.decided_by,
        decided_at=row.decided_at,
        decision_note=row.decision_note,
        policy_id=row.policy_id,
        policy_revision=row.policy_revision,
        evaluation=evaluation,
    )


def _page[T: Any](
    query: Select[T],
    columns: tuple[Any, Any],
    after: Keyset | None,
    *,
    newest_first: bool,
    limit: int,
) -> Select[T]:
    if after is not None:
        key = tuple_(*columns)
        query = query.where(key < tuple_(*after) if newest_first else key > tuple_(*after))
    order = [column.desc() for column in columns] if newest_first else list(columns)
    return query.order_by(*order).limit(limit + 1)


async def list_policies(
    conn: AsyncConnection, tenant_id: UUID, after: Keyset | None, limit: int
) -> list[Policy]:
    query = select(policies).where(policies.c.tenant_id == tenant_id)
    query = _page(
        query, (policies.c.created_at, policies.c.id), after, newest_first=False, limit=limit
    )
    return [policy_from_row(row) for row in await conn.execute(query)]


async def get_policy(
    conn: AsyncConnection, tenant_id: UUID, policy_id: UUID, *, for_update: bool = False
) -> Policy | None:
    query = select(policies).where(policies.c.tenant_id == tenant_id, policies.c.id == policy_id)
    if for_update:
        query = query.with_for_update()
    row = (await conn.execute(query)).first()
    return policy_from_row(row) if row else None


async def policies_for_action(
    conn: AsyncConnection, tenant_id: UUID, action: GovernedAction
) -> list[Policy]:
    query = select(policies).where(policies.c.tenant_id == tenant_id, policies.c.action == action)
    return [policy_from_row(row) for row in await conn.execute(query)]


async def insert_policy(conn: AsyncConnection, values: Mapping[str, Any]) -> None:
    await conn.execute(insert(policies).values(**values))


async def update_policy(
    conn: AsyncConnection, tenant_id: UUID, policy_id: UUID, values: Mapping[str, Any]
) -> None:
    await conn.execute(
        update(policies)
        .where(policies.c.tenant_id == tenant_id, policies.c.id == policy_id)
        .values(**values)
    )


async def get_approval(
    conn: AsyncConnection, tenant_id: UUID, approval_id: UUID, *, for_update: bool = False
) -> Approval | None:
    query = select(approvals).where(
        approvals.c.tenant_id == tenant_id, approvals.c.id == approval_id
    )
    if for_update:
        query = query.with_for_update()
    row = (await conn.execute(query)).first()
    return approval_from_row(row) if row else None


async def approval_by_idempotency_key(
    conn: AsyncConnection, tenant_id: UUID, key: str
) -> tuple[Approval, str | None] | None:
    query = select(approvals).where(
        approvals.c.tenant_id == tenant_id, approvals.c.idempotency_key == key
    )
    row = (await conn.execute(query)).first()
    return (approval_from_row(row), row.request_hash) if row else None


async def list_approvals(
    conn: AsyncConnection,
    tenant_id: UUID,
    filters: Mapping[str, Any],
    after: Keyset | None,
    limit: int,
) -> list[Approval]:
    query = select(approvals).where(approvals.c.tenant_id == tenant_id)
    for name, value in filters.items():
        if value is not None:
            query = query.where(approvals.c[name] == value)
    query = _page(
        query, (approvals.c.requested_at, approvals.c.id), after, newest_first=True, limit=limit
    )
    return [approval_from_row(row) for row in await conn.execute(query)]


async def approvals_for_version(
    conn: AsyncConnection, tenant_id: UUID, agent_id: UUID, version: int, action: GovernedAction
) -> list[Approval]:
    query = select(approvals).where(
        approvals.c.tenant_id == tenant_id,
        approvals.c.agent_id == agent_id,
        approvals.c.agent_version == version,
        approvals.c.action == action,
    )
    return [approval_from_row(row) for row in await conn.execute(query)]


async def insert_approval(conn: AsyncConnection, values: Mapping[str, Any]) -> None:
    await conn.execute(insert(approvals).values(**values))


async def update_approval(
    conn: AsyncConnection, tenant_id: UUID, approval_id: UUID, values: Mapping[str, Any]
) -> None:
    await conn.execute(
        update(approvals)
        .where(approvals.c.tenant_id == tenant_id, approvals.c.id == approval_id)
        .values(**values)
    )


async def published_version(
    conn: AsyncConnection, tenant_id: UUID, agent_id: UUID, version: int
) -> PublishedVersion | None:
    query = select(agent_versions).where(
        agent_versions.c.tenant_id == tenant_id,
        agent_versions.c.agent_id == agent_id,
        agent_versions.c.version == version,
    )
    row = (await conn.execute(query)).first()
    return PublishedVersion(row.agent_id, row.version, row.digest) if row else None


async def record_published_version(conn: AsyncConnection, values: Mapping[str, Any]) -> bool:
    result = await conn.execute(
        pg_insert(agent_versions)
        .values(**values)
        .on_conflict_do_nothing()
        .returning(agent_versions.c.version)
    )
    return result.first() is not None


async def evaluations_for_version(
    conn: AsyncConnection, tenant_id: UUID, agent_id: UUID, version: int
) -> list[EvaluationEvidence]:
    query = select(evaluation_results).where(
        evaluation_results.c.tenant_id == tenant_id,
        evaluation_results.c.agent_id == agent_id,
        evaluation_results.c.agent_version == version,
    )
    return [
        EvaluationEvidence(
            row.evaluation_id, row.suite_id, row.outcome, row.passed, row.failed, row.occurred_at
        )
        for row in await conn.execute(query)
    ]


async def record_evaluation(conn: AsyncConnection, values: Mapping[str, Any]) -> bool:
    result = await conn.execute(
        pg_insert(evaluation_results)
        .values(**values)
        .on_conflict_do_nothing()
        .returning(evaluation_results.c.evaluation_id)
    )
    return result.first() is not None


async def insert_audit(conn: AsyncConnection, values: Mapping[str, Any]) -> None:
    await conn.execute(insert(audit_events).values(**values))


async def list_audit(
    conn: AsyncConnection,
    tenant_id: UUID,
    resource_id: UUID | None,
    after: Keyset | None,
    limit: int,
) -> Sequence[Row[Any]]:
    query = select(audit_events).where(audit_events.c.tenant_id == tenant_id)
    if resource_id is not None:
        query = query.where(audit_events.c.resource_id == resource_id)
    query = _page(
        query,
        (audit_events.c.occurred_at, audit_events.c.id),
        after,
        newest_first=True,
        limit=limit,
    )
    return (await conn.execute(query)).all()
