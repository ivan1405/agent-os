"""Who may view, launch, manage or publish an agent. Evaluated from current state on every call."""

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID

from agentos_registry.domain.model import (
    AccessAction,
    Actor,
    Agent,
    AgentKind,
    Grant,
    GrantPermission,
    Lifecycle,
    Version,
    VersionStatus,
    Visibility,
)

LAUNCHABLE = frozenset({Lifecycle.ACTIVE, Lifecycle.DEPRECATED})


class Reason(StrEnum):
    ALLOWED = "allowed"
    NOT_FOUND = "not_found"
    NOT_VISIBLE = "not_visible"
    ROLE_INSUFFICIENT = "role_insufficient"
    NOT_OWNER = "not_owner"
    VERSION_NOT_FOUND = "version_not_found"
    VERSION_WITHDRAWN = "version_withdrawn"
    NO_PUBLISHED_VERSION = "no_published_version"
    AGENT_NOT_LAUNCHABLE = "agent_not_launchable"
    AGENT_RETIRED = "agent_retired"
    ASSISTANT_NOT_EXECUTABLE = "assistant_not_executable"


@dataclass(frozen=True, slots=True)
class Decision:
    reason: Reason
    version: Version | None = None

    @property
    def allowed(self) -> bool:
        return self.reason is Reason.ALLOWED

    @property
    def hidden(self) -> bool:
        """Users must see these denials as 404."""
        return self.reason in (Reason.NOT_FOUND, Reason.NOT_VISIBLE)


def permission_of(grants: Iterable[Grant], user_id: UUID) -> GrantPermission | None:
    for grant in grants:
        if grant.user_id == user_id:
            return grant.permission
    return None


def can_view(agent: Agent, permission: GrantPermission | None, actor: Actor) -> bool:
    if actor.tenant_id != agent.tenant_id:
        return False
    if actor.role == "admin" or agent.owner_id == actor.user_id:
        return True
    if permission is GrantPermission.MANAGE or agent.visibility is Visibility.TENANT:
        return True
    return agent.visibility is Visibility.RESTRICTED and permission is not None


def _manage_reason(agent: Agent, permission: GrantPermission | None, actor: Actor) -> Reason:
    if not can_view(agent, permission, actor):
        return Reason.NOT_VISIBLE
    if actor.role == "admin":
        return Reason.ALLOWED
    if actor.role == "viewer":
        return Reason.ROLE_INSUFFICIENT
    if agent.owner_id == actor.user_id or permission is GrantPermission.MANAGE:
        return Reason.ALLOWED
    return Reason.NOT_OWNER


def latest_published(versions: Iterable[Version]) -> Version | None:
    published = [item for item in versions if item.status is VersionStatus.PUBLISHED]
    return max(published, key=lambda item: item.version, default=None)


def decide(
    agent: Agent | None,
    grants: Iterable[Grant],
    versions: Iterable[Version],
    actor: Actor,
    action: AccessAction,
    version: int | None = None,
) -> Decision:
    if agent is None or agent.tenant_id != actor.tenant_id:
        return Decision(Reason.NOT_FOUND)
    permission = permission_of(grants, actor.user_id)
    if action is AccessAction.VIEW:
        visible = can_view(agent, permission, actor)
        return Decision(Reason.ALLOWED if visible else Reason.NOT_VISIBLE)
    if agent.kind is AgentKind.ASSISTANT and action in (AccessAction.LAUNCH, AccessAction.PUBLISH):
        return Decision(
            Reason.ASSISTANT_NOT_EXECUTABLE
            if can_view(agent, permission, actor)
            else Reason.NOT_VISIBLE
        )
    if action in (AccessAction.MANAGE, AccessAction.PUBLISH):
        reason = _manage_reason(agent, permission, actor)
        if reason is Reason.ALLOWED and action is AccessAction.PUBLISH:
            if agent.lifecycle is Lifecycle.RETIRED:
                reason = Reason.AGENT_RETIRED
        return Decision(reason)
    if not can_view(agent, permission, actor):
        return Decision(Reason.NOT_VISIBLE)
    if agent.lifecycle is Lifecycle.RETIRED:
        return Decision(Reason.AGENT_RETIRED)
    if agent.lifecycle not in LAUNCHABLE:
        return Decision(Reason.AGENT_NOT_LAUNCHABLE)
    items = list(versions)
    if version is None:
        latest = latest_published(items)
        if latest is None:
            return Decision(Reason.NO_PUBLISHED_VERSION)
        return Decision(Reason.ALLOWED, latest)
    match = next((item for item in items if item.version == version), None)
    if match is None:
        return Decision(Reason.VERSION_NOT_FOUND)
    if match.status is VersionStatus.WITHDRAWN:
        return Decision(Reason.VERSION_WITHDRAWN, match)
    return Decision(Reason.ALLOWED, match)


def effective_access(
    agent: Agent, permission: GrantPermission | None, actor: Actor
) -> dict[str, bool]:
    """The caller's access summary for list and detail responses (launch uses latest version)."""
    view = can_view(agent, permission, actor)
    manage = _manage_reason(agent, permission, actor) is Reason.ALLOWED
    is_agent = agent.kind is not AgentKind.ASSISTANT
    return {
        "view": view,
        "launch": is_agent
        and view
        and agent.lifecycle in LAUNCHABLE
        and agent.latest_version is not None,
        "manage": manage,
        "publish": is_agent and manage and agent.lifecycle is not Lifecycle.RETIRED,
    }
