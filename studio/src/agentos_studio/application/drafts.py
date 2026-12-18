"""Draft editing and publishing.

Publishing records a pending publication (idempotency key, the exact registry body) before
calling the registry, so a retry with the same key re-sends the same body under the same
registry idempotency key and never creates a second version, even when an earlier attempt's
outcome was unknown. Definite registry refusals discard the pending publication."""

import hashlib
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy.engine import Row

from agentos_studio.adapters.store import DraftStore
from agentos_studio.application.ports import (
    Actor,
    DraftNotFound,
    IdempotencyConflict,
    InvalidDraft,
    Registry,
    RegistryRejected,
    RegistryUnavailable,
)
from agentos_studio.domain.definition import (
    Catalog,
    Problem,
    publish_problems,
    registration_body,
    save_problems,
    version_body,
)

_log = logging.getLogger("agentos.studio")


def utcnow() -> datetime:
    return datetime.now(UTC)


class DraftService:
    def __init__(
        self,
        store: DraftStore,
        registry: Registry,
        catalog: Catalog,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self._store = store
        self._registry = registry
        self.catalog = catalog
        self._clock = clock

    def problems(self, content: dict[str, Any]) -> list[Problem]:
        return publish_problems(content, self.catalog)

    async def create(self, tenant_id: UUID, actor: Actor, content: dict[str, Any]) -> Row[Any]:
        blocking = save_problems(content)
        if blocking:
            raise InvalidDraft(blocking)
        return await self._store.create(tenant_id, actor.user_id, content, self._clock())

    async def get(self, tenant_id: UUID, draft_id: UUID) -> Row[Any]:
        row = await self._store.get(tenant_id, draft_id)
        if row is None:
            raise DraftNotFound()
        return row

    async def page(self, tenant_id: UUID, before: int | None, limit: int) -> list[Row[Any]]:
        return await self._store.page(tenant_id, before, limit)

    async def versions(
        self, tenant_id: UUID, draft_id: UUID, before: int | None, limit: int
    ) -> list[Row[Any]]:
        await self.get(tenant_id, draft_id)
        return await self._store.versions(tenant_id, draft_id, before, limit)

    async def update(
        self,
        tenant_id: UUID,
        actor: Actor,
        draft_id: UUID,
        expected: frozenset[int] | None,
        changes: dict[str, Any],
    ) -> Row[Any]:
        def change(content: dict[str, Any]) -> dict[str, Any]:
            merged = {**content, **changes}
            blocking = save_problems(merged)
            if blocking:
                raise InvalidDraft(blocking)
            return merged

        return await self._store.update(
            tenant_id, draft_id, actor.user_id, expected, change, self._clock()
        )

    async def publish(
        self,
        tenant_id: UUID,
        actor: Actor,
        draft_id: UUID,
        key: str,
        expected: frozenset[int] | None,
        revert_to: int | None = None,
    ) -> tuple[Row[Any], bool]:
        """The publication and whether it is a replay: False only for the one request that
        recorded the version, also when an earlier attempt with this key had an unknown outcome."""
        kind = "publish" if revert_to is None else "revert"
        fingerprint = hashlib.sha256(f"{kind}:{revert_to}".encode()).hexdigest()
        scope = f"{tenant_id}:{draft_id}:{key}".encode()
        registry_key = "studio-" + hashlib.sha256(scope).hexdigest()[:48]

        def prepare(
            content: dict[str, Any], revision: int
        ) -> tuple[dict[str, Any], dict[str, Any]]:
            problems = publish_problems(content, self.catalog)
            if problems:
                raise InvalidDraft(problems)
            return (
                version_body(tenant_id, actor.user_id, actor.role, draft_id, revision, content),
                registration_body(tenant_id, actor.user_id, content),
            )

        row = await self._store.start_publication(
            tenant_id=tenant_id,
            draft_id=draft_id,
            key=key,
            kind=kind,
            fingerprint=fingerprint,
            expected=expected,
            revert_to=revert_to,
            actor_id=actor.user_id,
            registry_key=registry_key,
            now=self._clock(),
            prepare=prepare,
        )
        if row.fingerprint != fingerprint:
            raise IdempotencyConflict()
        if row.state == "published":
            return row, True
        try:
            agent_id = await self._agent(tenant_id, draft_id)
            published = await self._registry.publish_version(
                agent_id, row.registry_body, row.registry_key
            )
        except RegistryRejected:
            await self._store.discard(row.id)
            raise
        if published.agent_id != agent_id:
            raise RegistryUnavailable()
        completed = await self._store.complete(row.id, published)
        if completed is None:
            raise RegistryUnavailable()
        row, created = completed
        if not created:
            return row, True
        _log.info(
            "draft published",
            extra={
                "fields": {
                    "draft_id": str(draft_id),
                    "agent_id": str(agent_id),
                    "version": published.version,
                    "kind": kind,
                }
            },
        )
        return row, False

    async def _agent(self, tenant_id: UUID, draft_id: UUID) -> UUID:
        draft = await self.get(tenant_id, draft_id)
        if draft.agent_id is not None:
            return UUID(str(draft.agent_id))
        agent_id = await self._registry.create_agent(
            dict(draft.registration), f"studio-agent-{draft_id}"
        )
        await self._store.set_agent(tenant_id, draft_id, agent_id)
        return agent_id
