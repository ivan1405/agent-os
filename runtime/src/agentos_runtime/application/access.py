from uuid import UUID

from agentos_runtime.application.ports import (
    Actor,
    ApprovalRequirements,
    DependencyUnavailable,
    Governance,
    LaunchDenied,
    Registry,
)
from agentos_runtime.domain.definition import PublishedVersion

EXECUTE = "agent.execute"


async def authorize_launch(
    registry: Registry,
    requirements: ApprovalRequirements,
    governance: Governance,
    *,
    tenant_id: UUID,
    agent_id: UUID,
    version: int,
    actor: Actor,
) -> PublishedVersion:
    """Registry access for the exact version, then, only when Core requires approval of
    `agent.execute` for the tenant, a governance decision bound to that version and digest.
    Every doubt denies; tenants without the rule never depend on governance."""
    published = await registry.launch(tenant_id, agent_id, version, actor)
    if published.version != version or published.agent_id != agent_id:
        raise DependencyUnavailable("registry")
    if EXECUTE not in await requirements.required_actions(tenant_id):
        return published
    decision = await governance.decide(
        tenant_id, agent_id, version, action=EXECUTE, digest=published.digest
    )
    if not decision.allowed:
        raise LaunchDenied("approval_required", decision.reason)
    return published
