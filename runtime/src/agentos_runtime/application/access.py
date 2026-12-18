from uuid import UUID

from agentos_runtime.application.ports import (
    Actor,
    DependencyUnavailable,
    Governance,
    LaunchDenied,
    Licensing,
    Registry,
)
from agentos_runtime.domain.definition import PublishedVersion

GOVERNANCE_ENTITLEMENT = "governance"


async def authorize_launch(
    registry: Registry,
    governance: Governance,
    licensing: Licensing,
    *,
    tenant_id: UUID,
    agent_id: UUID,
    version: int,
    actor: Actor,
) -> PublishedVersion:
    """Registry access for the exact version, then (only when Core says the tenant requires it)
    a governance approval bound to that version and digest. Every doubt denies."""
    published = await registry.launch(tenant_id, agent_id, version, actor)
    if published.version != version or published.agent_id != agent_id:
        raise DependencyUnavailable("registry")
    if not published.approval_required:
        return published
    if not await licensing.active(tenant_id, GOVERNANCE_ENTITLEMENT):
        raise LaunchDenied("approval_unavailable")
    approval = await governance.approval(tenant_id, agent_id, version, published.digest)
    if (
        approval.decision != "approved"
        or approval.agent_version != version
        or approval.digest != published.digest
    ):
        raise LaunchDenied("approval_required")
    return published
