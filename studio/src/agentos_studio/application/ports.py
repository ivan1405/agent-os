from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from agentos_studio.domain.definition import Problem


@dataclass(frozen=True, slots=True)
class Actor:
    user_id: UUID
    role: str


@dataclass(frozen=True, slots=True)
class PublishedVersion:
    agent_id: UUID
    version: int
    digest: str
    published_at: datetime


class DraftNotFound(Exception):
    pass


class VersionNotFound(Exception):
    pass


class PreconditionFailed(Exception):
    def __init__(self, current: int) -> None:
        super().__init__("draft revision changed")
        self.current = current


class InvalidDraft(Exception):
    def __init__(self, problems: list[Problem]) -> None:
        super().__init__("draft is invalid")
        self.problems = problems


class IdempotencyConflict(Exception):
    pass


class RegistryUnavailable(Exception):
    """No definite answer; the same request may be retried with the same idempotency key."""


class RegistryRejected(Exception):
    """A definite refusal (403, 404, 409 or 422); retrying the same request cannot succeed."""

    def __init__(self, status: int, details: list[dict[str, str]]) -> None:
        super().__init__(f"registry rejected the request ({status})")
        self.status = status
        self.details = details


class Registry(Protocol):
    async def create_agent(self, body: dict[str, Any], key: str) -> UUID: ...

    async def publish_version(
        self, agent_id: UUID, body: dict[str, Any], key: str
    ) -> PublishedVersion: ...
