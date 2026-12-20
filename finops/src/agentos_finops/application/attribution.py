"""Who and which team a cost line belongs to, resolved at query time from current assignments."""

from typing import Any

from sqlalchemy import ColumnElement, func, literal_column, select

from agentos_finops.adapters.tables import cost_lines, member_teams, team_allocations

UNASSIGNED_TEAM = "unassigned"
UNATTRIBUTED_PERSON = "unattributed"


def person_expression() -> ColumnElement[Any]:
    """The person behind the usage: who it was imported for, else who started the native run."""
    return func.coalesce(cost_lines.c.imported_by, cost_lines.c.initiated_by)


def team_expression() -> ColumnElement[Any]:
    """The agent's team allocation, else the person's team, else `unassigned` (current state)."""
    agent_team = (
        select(team_allocations.c.team)
        .where(
            team_allocations.c.tenant_id == cost_lines.c.tenant_id,
            team_allocations.c.agent_id == cost_lines.c.agent_id,
        )
        .scalar_subquery()
    )
    person_team = (
        select(member_teams.c.team)
        .where(
            member_teams.c.tenant_id == cost_lines.c.tenant_id,
            member_teams.c.user_id == person_expression(),
        )
        .scalar_subquery()
    )
    return func.coalesce(agent_team, person_team, literal_column(f"'{UNASSIGNED_TEAM}'"))
