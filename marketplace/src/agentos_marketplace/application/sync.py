"""Keeps the agent projection current: full export from the registry plus event updates."""

import logging
from uuid import UUID

from agentos_messaging import EventEnvelope

from agentos_marketplace.application.ports import RegistryGateway, UnitOfWork
from agentos_marketplace.domain.projection import from_registry

_log = logging.getLogger("agentos.marketplace.sync")
CONSUMER = "marketplace"
CONSUMED_EVENTS = (
    "agent.registered.v1",
    "agent.updated.v1",
    "agent.version.published.v1",
    "agent.version.withdrawn.v1",
)


class CatalogSync:
    """Initial (and periodic) sync so a late deployment sees agents created before it existed."""

    def __init__(self, registry: RegistryGateway, uow: UnitOfWork, page_size: int = 100) -> None:
        self._registry = registry
        self._uow = uow
        self._page_size = page_size

    async def run_once(self) -> int:
        cursor: str | None = None
        seen = 0
        while True:
            items, cursor = await self._registry.export_page(cursor, self._page_size)
            async with self._uow() as repo:
                for item in items:
                    await repo.upsert_projection(from_registry(item))
            seen += len(items)
            if cursor is None:
                break
        _log.info("catalog synced", extra={"fields": {"agents": seen}})
        return seen


class RegistryEventHandler:
    """Events are notifications: re-read the agent and apply it when its revision is newer."""

    def __init__(self, registry: RegistryGateway, uow: UnitOfWork) -> None:
        self._registry = registry
        self._uow = uow

    async def __call__(self, envelope: EventEnvelope) -> None:
        agent_id = UUID(str(envelope.data["agent_id"]))
        item = await self._registry.get_agent(envelope.tenant_id, agent_id)
        async with self._uow() as repo:
            if not await repo.claim(envelope, CONSUMER):
                return
            if item is None or item.get("tenant_id") != str(envelope.tenant_id):
                _log.info(
                    "event for unknown agent ignored",
                    extra={"fields": {"event_id": str(envelope.id), "event": envelope.ref}},
                )
                return
            await repo.upsert_projection(from_registry(item))
