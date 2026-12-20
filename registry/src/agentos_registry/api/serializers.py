"""Domain objects to contract JSON. Public shapes never include private instructions."""

from typing import Any

from agentos_registry.application.ports import AgentBundle
from agentos_registry.application.service import AgentView
from agentos_registry.domain.access import Decision, effective_access
from agentos_registry.domain.model import Actor, Agent, AgentKind, CardImport, Grant, Version
from agentos_registry.domain.similarity import DuplicateCluster, SimilarAgent
from agentos_registry.domain.snapshot import public_view


def _agent_base(agent: Agent) -> dict[str, Any]:
    return {
        "id": agent.id,
        "tenant_id": agent.tenant_id,
        "kind": agent.kind,
        "name": agent.name,
        "description": agent.description,
        "owner_id": agent.owner_id,
        "team": agent.team,
        "tags": agent.tags,
        "capabilities": agent.capabilities,
        "provider": agent.provider,
        "protocol": agent.protocol,
        "endpoint_url": agent.endpoint_url,
        "visibility": agent.visibility,
        "lifecycle": agent.lifecycle,
        "provenance": {
            "source": agent.provenance.source,
            "registered_by": agent.provenance.registered_by,
            "import_id": agent.provenance.import_id,
            "card_digest": agent.provenance.card_digest,
            "untrusted_fields": agent.provenance.untrusted_fields,
            "external_id": agent.provenance.external_id,
        },
        "execution": {"mode": agent.execution_mode, "endpoint_verified": False},
        "latest_version": agent.latest_version,
        "revision": agent.revision,
        "created_at": agent.created_at,
        "updated_at": agent.updated_at,
    }


def agent_out(view: AgentView, actor: Actor) -> dict[str, Any]:
    body = _agent_base(view.agent)
    body["access"] = effective_access(view.agent, view.permission, actor)
    return body


def similar_agent_out(match: SimilarAgent[AgentView], actor: Actor) -> dict[str, Any]:
    return {
        "agent": agent_out(match.agent, actor),
        "score": match.score,
        "reasons": match.reasons,
    }


def duplicate_cluster_out(cluster: DuplicateCluster[AgentView], actor: Actor) -> dict[str, Any]:
    return {
        "id": cluster.id,
        "score": cluster.score,
        "reasons": cluster.reasons,
        "agents": [agent_out(view, actor) for view in cluster.agents],
    }


def grant_out(grant: Grant) -> dict[str, Any]:
    return {
        "agent_id": grant.agent_id,
        "user_id": grant.user_id,
        "permission": grant.permission,
        "granted_by": grant.granted_by,
        "granted_at": grant.granted_at,
    }


def version_summary(version: Version) -> dict[str, Any]:
    return {
        "agent_id": version.agent_id,
        "version": version.version,
        "status": version.status.value,
        "digest": version.digest,
        "source": version.source,
        "published_by": version.published_by,
        "published_at": version.published_at,
        "withdrawn_at": version.withdrawn_at,
        "model": version.snapshot.get("model"),
        "tools": list(version.snapshot.get("tools") or []),
        "capabilities": list(version.snapshot.get("capabilities") or []),
    }


def public_version(version: Version) -> dict[str, Any]:
    body = version_summary(version)
    body["tenant_id"] = version.tenant_id
    body["snapshot"] = public_view(version.snapshot)
    return body


def internal_version(version: Version, kind: AgentKind) -> dict[str, Any]:
    body = version_summary(version)
    body["tenant_id"] = version.tenant_id
    body["kind"] = kind
    snapshot = public_view(version.snapshot)
    snapshot["instructions"] = version.snapshot.get("instructions")
    body["snapshot"] = snapshot
    return body


def internal_agent(bundle: AgentBundle) -> dict[str, Any]:
    body = _agent_base(bundle.agent)
    body["grants"] = [grant_out(grant) for grant in bundle.grants]
    body["versions"] = [version_summary(version) for version in bundle.versions]
    return body


def import_out(item: CardImport) -> dict[str, Any]:
    return {
        "id": item.id,
        "tenant_id": item.tenant_id,
        "status": item.status,
        "card_digest": item.card_digest,
        "proposal": item.proposal,
        "warnings": item.warnings,
        "created_by": item.created_by,
        "created_at": item.created_at,
        "decided_by": item.decided_by,
        "decided_at": item.decided_at,
        "agent_id": item.agent_id,
    }


def launch_endpoint(agent: Agent | None, version: Version) -> dict[str, Any] | None:
    """The resolved version's own endpoint, else the agent's current default."""
    endpoint: dict[str, Any] | None = version.snapshot.get("endpoint")
    if endpoint is None and agent is not None and agent.endpoint_url and agent.protocol:
        endpoint = {
            "url": agent.endpoint_url,
            "protocol": agent.protocol,
            "protocol_binding": None,
            "protocol_version": None,
        }
    return endpoint


def decision_out(decision: Decision, agent: Agent | None, agent_id: Any) -> dict[str, Any]:
    version = decision.version
    return {
        "decision": "allow" if decision.allowed else "deny",
        "reason": decision.reason.value,
        "agent_id": agent_id,
        "version": version.version if version else None,
        "version_status": version.status.value if version else None,
        "digest": version.digest if version and decision.allowed else None,
        "kind": agent.kind if agent else None,
        "endpoint": launch_endpoint(agent, version) if version and decision.allowed else None,
    }
