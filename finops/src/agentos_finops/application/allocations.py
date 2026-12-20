"""Agent-to-team and person-to-team assignments used by the team breakdown and team budgets
(current assignment; an agent allocation wins over the person's team)."""

from collections.abc import Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Row, delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncConnection

from agentos_finops.adapters.tables import member_teams, team_allocations


async def list_allocations(conn: AsyncConnection, tenant_id: UUID) -> Sequence[Row[Any]]:
    return (
        await conn.execute(
            select(team_allocations)
            .where(team_allocations.c.tenant_id == tenant_id)
            .order_by(team_allocations.c.team, team_allocations.c.agent_id)
        )
    ).all()


async def assign_team(
    conn: AsyncConnection, tenant_id: UUID, agent_id: UUID, team: str, actor: UUID, now: datetime
) -> Row[Any]:
    statement = pg_insert(team_allocations).values(
        tenant_id=tenant_id, agent_id=agent_id, team=team, updated_by=actor, updated_at=now
    )
    return (
        await conn.execute(
            statement.on_conflict_do_update(
                index_elements=["tenant_id", "agent_id"],
                set_={"team": team, "updated_by": actor, "updated_at": now},
            ).returning(*team_allocations.c)
        )
    ).one()


async def remove_assignment(conn: AsyncConnection, tenant_id: UUID, agent_id: UUID) -> bool:
    result = await conn.execute(
        delete(team_allocations)
        .where(team_allocations.c.tenant_id == tenant_id, team_allocations.c.agent_id == agent_id)
        .returning(team_allocations.c.agent_id)
    )
    return result.first() is not None


async def list_member_teams(conn: AsyncConnection, tenant_id: UUID) -> Sequence[Row[Any]]:
    return (
        await conn.execute(
            select(member_teams)
            .where(member_teams.c.tenant_id == tenant_id)
            .order_by(member_teams.c.team, member_teams.c.user_id)
        )
    ).all()


async def assign_member_team(
    conn: AsyncConnection, tenant_id: UUID, user_id: str, team: str, actor: UUID, now: datetime
) -> Row[Any]:
    statement = pg_insert(member_teams).values(
        tenant_id=tenant_id, user_id=user_id, team=team, updated_by=actor, updated_at=now
    )
    return (
        await conn.execute(
            statement.on_conflict_do_update(
                index_elements=["tenant_id", "user_id"],
                set_={"team": team, "updated_by": actor, "updated_at": now},
            ).returning(*member_teams.c)
        )
    ).one()


async def remove_member_team(conn: AsyncConnection, tenant_id: UUID, user_id: str) -> bool:
    result = await conn.execute(
        delete(member_teams)
        .where(member_teams.c.tenant_id == tenant_id, member_teams.c.user_id == user_id)
        .returning(member_teams.c.user_id)
    )
    return result.first() is not None
