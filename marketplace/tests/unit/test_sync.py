import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from uuid import UUID

from agentos_messaging import EventEnvelope
from agentos_messaging.testing import InMemoryBroker

from agentos_marketplace.application.errors import RegistryUnavailable
from agentos_marketplace.application.sync import CatalogSync, RegistryEventHandler
from agentos_marketplace.domain.model import Actor, AgentProjection
from agentos_marketplace.worker import sync_until_done
from tests.conftest import CONTOSO, GRACE, NORTHWIND, OMAR
from tests.fakes import FakeRegistry


class MemoryRepo:
    def __init__(self) -> None:
        self.projections: dict[tuple[UUID, UUID], AgentProjection] = {}
        self.inbox: set[tuple[UUID, str]] = set()

    async def upsert_projection(self, agent: AgentProjection) -> bool:
        key = (agent.tenant_id, agent.agent_id)
        current = self.projections.get(key)
        if current is not None and current.revision >= agent.revision:
            return False
        self.projections[key] = agent
        return True

    async def claim(self, envelope: EventEnvelope, consumer: str) -> bool:
        key = (envelope.id, consumer)
        if key in self.inbox:
            return False
        self.inbox.add(key)
        return True


class MemoryUow:
    def __init__(self) -> None:
        self.repo = MemoryRepo()

    @asynccontextmanager
    async def __call__(self) -> AsyncIterator[MemoryRepo]:
        yield self.repo


class Gateway:
    """Calls the fake registry's handlers directly, counting reads."""

    def __init__(self, fake: FakeRegistry, failures: int = 0) -> None:
        self.fake = fake
        self.failures = failures
        self.pages: list[str | None] = []
        self.reads = 0

    async def export_page(
        self, cursor: str | None, limit: int
    ) -> tuple[list[dict[str, Any]], str | None]:
        if self.failures:
            self.failures -= 1
            raise RegistryUnavailable("down")
        self.pages.append(cursor)
        items = list(self.fake.agents.values())
        start = int(cursor or 0)
        more = start + limit < len(items)
        return items[start : start + limit], str(start + limit) if more else None

    async def get_agent(self, tenant_id: UUID, agent_id: UUID) -> dict[str, Any] | None:
        self.reads += 1
        agent = self.fake.agents.get(str(agent_id))
        return agent if agent and agent["tenant_id"] == str(tenant_id) else None

    async def check_access(
        self, actor: Actor, action: str, agent_id: UUID, version: int | None
    ) -> dict[str, Any]:
        raise AssertionError("not used")


async def test_catalog_sync_pages_through_every_tenant() -> None:
    fake = FakeRegistry()
    for index in range(5):
        fake.register(NORTHWIND if index % 2 else CONTOSO, GRACE, f"Agent {index}")
    uow = MemoryUow()
    gateway = Gateway(fake)
    assert await CatalogSync(gateway, uow, page_size=2).run_once() == 5
    assert gateway.pages == [None, "2", "4"]
    tenants = sorted(str(tenant) for tenant, _ in uow.repo.projections)
    assert tenants == sorted([str(CONTOSO)] * 3 + [str(NORTHWIND)] * 2)


async def test_older_revisions_never_overwrite_newer_ones() -> None:
    fake = FakeRegistry()
    agent = fake.register(NORTHWIND, GRACE, "Agent")
    stale = {**agent}
    fake.publish(agent["id"])
    uow = MemoryUow()
    handler = RegistryEventHandler(Gateway(fake), uow)
    await handler(fake.event("agent.version.published.v1", agent["id"], version=1))
    from agentos_marketplace.domain.projection import from_registry

    assert await uow.repo.upsert_projection(from_registry(stale)) is False
    projection = uow.repo.projections[(NORTHWIND, UUID(agent["id"]))]
    assert (projection.revision, projection.latest_version) == (2, 1)


async def test_event_handler_is_idempotent_on_redelivery() -> None:
    fake = FakeRegistry()
    agent = fake.register(NORTHWIND, GRACE, "Agent")
    broker = InMemoryBroker()
    await broker.publish(fake.event("agent.registered.v1", agent["id"]))
    uow = MemoryUow()
    handler = RegistryEventHandler(Gateway(fake), uow)
    await broker.deliver("agent.registered.v1", handler, times=3)
    assert len(uow.repo.inbox) == 1
    assert list(uow.repo.projections) == [(NORTHWIND, UUID(agent["id"]))]


async def test_event_for_another_tenant_or_missing_agent_is_ignored() -> None:
    fake = FakeRegistry()
    agent = fake.register(NORTHWIND, GRACE, "Agent")
    envelope = fake.event("agent.registered.v1", agent["id"])
    forged = EventEnvelope.new(
        "agent.registered.v1", producer="registry", tenant_id=CONTOSO, data=envelope.data
    )
    uow = MemoryUow()
    await RegistryEventHandler(Gateway(fake), uow)(forged)
    assert uow.repo.projections == {}
    assert len(uow.repo.inbox) == 1


async def test_initial_sync_retries_until_the_registry_answers() -> None:
    fake = FakeRegistry()
    fake.register(CONTOSO, OMAR, "Agent")
    uow = MemoryUow()
    gateway = Gateway(fake, failures=2)
    done = await sync_until_done(CatalogSync(gateway, uow), asyncio.Event(), retry_seconds=0.01)
    assert done is True
    assert gateway.failures == 0 and len(uow.repo.projections) == 1


async def test_initial_sync_stops_when_asked() -> None:
    stop = asyncio.Event()
    stop.set()
    gateway = Gateway(FakeRegistry(), failures=1)
    assert await sync_until_done(CatalogSync(gateway, MemoryUow()), stop, 0.01) is False
    assert gateway.pages == []
