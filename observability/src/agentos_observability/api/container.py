from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime

from agentos_auth import Auth
from agentos_service_kit import ReadinessCheck
from sqlalchemy.ext.asyncio import AsyncEngine

from agentos_observability.adapters.cursor import CursorCodec


def utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass
class Container:
    """Everything a request handler needs; built from the environment or by tests."""

    engine: AsyncEngine
    auth: Auth
    cursors: CursorCodec
    readiness: dict[str, ReadinessCheck] = field(default_factory=dict)
    max_window_days: int = 400
    clock: Callable[[], datetime] = utc_now
    closers: list[Callable[[], Awaitable[None]]] = field(default_factory=list)
