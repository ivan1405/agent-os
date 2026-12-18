from collections.abc import Callable
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

Clock = Callable[[], datetime]


class PortUnavailableError(Exception):
    """A dependency behind a port could not answer. The operation is denied."""


class ExecutionFailedError(Exception):
    """Runtime answered but could not produce an output for this case."""


class LiveRunner(Protocol):
    """Executes one exact agent version for one case input through runtime."""

    async def execute(
        self, tenant_id: UUID, agent_id: UUID, agent_version: int, case_input: Any
    ) -> Any: ...


class ExecutionLicense(Protocol):
    """Whether the tenant holds the execution capability (the runtime entitlement)."""

    async def active(self, tenant_id: UUID) -> bool: ...


class HeaderProvider(Protocol):
    async def headers(self) -> dict[str, str]: ...
