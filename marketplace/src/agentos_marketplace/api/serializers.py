from typing import Any

from agentos_marketplace.application.service import LaunchHandoff
from agentos_marketplace.domain.model import Actor, AgentProjection, Listing
from agentos_marketplace.domain.visibility import discoverable, may_manage, offered_version


def agent_summary(agent: AgentProjection) -> dict[str, Any]:
    return {
        "id": agent.agent_id,
        "kind": agent.kind,
        "name": agent.name,
        "description": agent.description,
        "owner_id": agent.owner_id,
        "team": agent.team,
        "tags": agent.tags,
        "capabilities": agent.capabilities,
        "provider": agent.provider,
        "protocol": agent.protocol,
        "lifecycle": agent.lifecycle,
        "untrusted_fields": agent.untrusted_fields,
    }


def version_out(version: dict[str, Any]) -> dict[str, Any]:
    return {
        "version": version["version"],
        "status": version["status"],
        "digest": version["digest"],
        "source": version.get("source"),
        "published_at": version["published_at"],
        "model": version.get("model"),
        "tools": list(version.get("tools") or []),
        "capabilities": list(version.get("capabilities") or []),
    }


def listing_out(listing: Listing, agent: AgentProjection, actor: Actor) -> dict[str, Any]:
    offered = offered_version(listing, agent)
    return {
        "id": listing.id,
        "tenant_id": listing.tenant_id,
        "agent_id": listing.agent_id,
        "status": listing.status,
        "category": listing.category,
        "pinned_version": listing.version,
        "version": offered["version"] if offered else None,
        "available": discoverable(listing, agent, actor),
        "offered_version": version_out(offered) if offered else None,
        "agent": agent_summary(agent),
        "published_by": listing.published_by,
        "published_at": listing.published_at,
        "withdrawn_at": listing.withdrawn_at,
        "withdrawal_reason": listing.withdrawal_reason.value if listing.withdrawal_reason else None,
    }


def listing_detail(listing: Listing, agent: AgentProjection, actor: Actor) -> dict[str, Any]:
    body = listing_out(listing, agent, actor)
    offered = [
        version
        for version in agent.versions
        if version["status"] == "published"
        and (listing.version is None or version["version"] == listing.version)
    ]
    body["versions"] = [version_out(version) for version in offered]
    body["can_manage"] = may_manage(agent, actor)
    return body


def listable_agent(agent: AgentProjection, listing: Listing | None) -> dict[str, Any]:
    body = agent_summary(agent)
    body["latest_version"] = agent.latest_version
    body["listing"] = (
        {"id": listing.id, "status": listing.status, "category": listing.category}
        if listing
        else None
    )
    return body


def handoff_out(handoff: LaunchHandoff) -> dict[str, Any]:
    hosted = handoff.kind == "native"
    endpoint = handoff.endpoint or {}
    return {
        "listing_id": handoff.listing.id,
        "tenant_id": handoff.listing.tenant_id,
        "agent_id": handoff.listing.agent_id,
        "version": handoff.version,
        "digest": handoff.digest,
        "kind": handoff.kind,
        "target": {
            "mode": "hosted" if hosted else "external",
            "module": "runtime" if hosted else None,
            "endpoint_url": None if hosted else endpoint.get("url", handoff.agent.endpoint_url),
            "protocol": None if hosted else endpoint.get("protocol", handoff.agent.protocol),
        },
        "authorized_at": handoff.authorized_at,
    }
