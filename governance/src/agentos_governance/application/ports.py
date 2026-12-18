from collections.abc import Callable
from datetime import datetime
from typing import Protocol
from uuid import UUID

from agentos_governance.domain.model import GovernedAction

Clock = Callable[[], datetime]


class PortUnavailableError(Exception):
    """A dependency behind a port could not answer. Callers deny the action."""


class ApprovalRequirements(Protocol):
    """Core (identity) records which governed actions need approval in a tenant."""

    source: str

    async def required_actions(self, tenant_id: UUID) -> frozenset[GovernedAction]: ...


class GovernanceLicense(Protocol):
    async def active(self, tenant_id: UUID) -> bool: ...


class HeaderProvider(Protocol):
    async def headers(self) -> dict[str, str]: ...
