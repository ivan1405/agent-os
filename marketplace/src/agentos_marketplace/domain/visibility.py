"""Local visibility rules on the projection. The registry stays authoritative: publish, withdraw
and launch re-check it; these rules only filter what discovery shows."""

from typing import Any

from agentos_marketplace.domain.model import (
    LAUNCHABLE,
    Actor,
    AgentProjection,
    Listing,
    ListingStatus,
)


def can_view(agent: AgentProjection, actor: Actor) -> bool:
    if agent.tenant_id != actor.tenant_id:
        return False
    if actor.role == "admin" or agent.owner_id == actor.user_id:
        return True
    permission = agent.permission_of(actor.user_id)
    if permission == "manage" or agent.visibility == "tenant":
        return True
    return agent.visibility == "restricted" and permission is not None


def may_manage(agent: AgentProjection, actor: Actor) -> bool:
    if not can_view(agent, actor) or actor.role == "viewer":
        return False
    return (
        actor.role == "admin"
        or agent.owner_id == actor.user_id
        or agent.permission_of(actor.user_id) == "manage"
    )


def offered_version(listing: Listing, agent: AgentProjection) -> dict[str, Any] | None:
    """The version a listing offers now: its pin, else the latest published version."""
    number = listing.version if listing.version is not None else agent.latest_version
    if number is None:
        return None
    version = agent.version(number)
    if version is None or version["status"] != "published":
        return None
    return version


def discoverable(listing: Listing, agent: AgentProjection, actor: Actor) -> bool:
    return (
        listing.tenant_id == actor.tenant_id
        and agent.kind != "assistant"
        and listing.status is ListingStatus.PUBLISHED
        and agent.lifecycle in LAUNCHABLE
        and can_view(agent, actor)
        and offered_version(listing, agent) is not None
    )


def can_inspect(listing: Listing, agent: AgentProjection, actor: Actor) -> bool:
    """Managers also see their withdrawn or currently unavailable listings."""
    return agent.kind != "assistant" and (
        discoverable(listing, agent, actor) or may_manage(agent, actor)
    )
