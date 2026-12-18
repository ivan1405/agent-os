from typing import Any
from uuid import UUID

from agentos_marketplace.domain.model import AgentProjection

_VERSION_FIELDS = (
    "version",
    "status",
    "digest",
    "source",
    "published_at",
    "withdrawn_at",
    "model",
    "tools",
    "capabilities",
)


def from_registry(item: dict[str, Any]) -> AgentProjection:
    """Map a registry InternalAgent document; private fields are never part of it."""
    return AgentProjection(
        tenant_id=UUID(item["tenant_id"]),
        agent_id=UUID(item["id"]),
        kind=item["kind"],
        name=item["name"],
        description=item["description"],
        owner_id=UUID(item["owner_id"]),
        team=item.get("team"),
        tags=list(item.get("tags") or []),
        capabilities=list(item.get("capabilities") or []),
        provider=item.get("provider"),
        protocol=item.get("protocol"),
        endpoint_url=item.get("endpoint_url"),
        visibility=item["visibility"],
        lifecycle=item["lifecycle"],
        untrusted_fields=list(item.get("provenance", {}).get("untrusted_fields") or []),
        revision=int(item["revision"]),
        latest_version=item.get("latest_version"),
        grants=[
            {"user_id": str(grant["user_id"]), "permission": grant["permission"]}
            for grant in item.get("grants") or []
        ],
        versions=[
            {name: version.get(name) for name in _VERSION_FIELDS}
            for version in item.get("versions") or []
        ],
    )
