"""Marketplace use cases. Discovery reads the projection; publish, withdraw and launch ask the
registry so a stale projection never grants access."""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from agentos_marketplace.application.cursors import Cursors
from agentos_marketplace.application.errors import (
    AGENT_NOT_FOUND,
    LISTING_NOT_FOUND,
    BadRequest,
    Conflict,
    DependencyUnavailable,
    Forbidden,
    NotFound,
    RegistryUnavailable,
)
from agentos_marketplace.application.ports import (
    ApprovalGate,
    GateResult,
    ListingFilters,
    RegistryGateway,
    Repository,
    UnitOfWork,
)
from agentos_marketplace.domain.model import (
    LAUNCHABLE,
    Actor,
    AgentProjection,
    Category,
    Listing,
    ListingStatus,
    WithdrawalReason,
)
from agentos_marketplace.domain.projection import from_registry
from agentos_marketplace.domain.social import Comment, Engagement
from agentos_marketplace.domain.visibility import can_inspect, can_view, discoverable

_log = logging.getLogger("agentos.marketplace")
HIDDEN = frozenset({"not_found", "not_visible"})
UNAVAILABLE = "The registry is unavailable; try again shortly."


def _utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class Page[T]:
    items: list[T]
    next_cursor: str | None


@dataclass(frozen=True, slots=True)
class LaunchHandoff:
    listing: Listing
    agent: AgentProjection
    version: int
    digest: str
    kind: str
    authorized_at: datetime
    endpoint: dict[str, Any] | None = None


class MarketplaceService:
    def __init__(
        self,
        uow: UnitOfWork,
        registry: RegistryGateway,
        cursors: Cursors,
        approvals: ApprovalGate,
        clock: Callable[[], datetime] = _utcnow,
    ) -> None:
        self._uow = uow
        self._registry = registry
        self._approvals = approvals
        self._cursors = cursors
        self._clock = clock

    # ---- helpers -------------------------------------------------------------------------

    def _after(self, scope: str, cursor: str | None) -> tuple[str, UUID] | None:
        if cursor is None:
            return None
        position = self._cursors.decode(scope, cursor)
        try:
            return str(position[0]), UUID(position[1])
        except (IndexError, TypeError, ValueError):
            raise BadRequest("The cursor is invalid for this listing.") from None

    async def _ask(self, actor: Actor, action: str, agent_id: UUID, version: int | None) -> Any:
        try:
            return await self._registry.check_access(actor, action, agent_id, version)
        except RegistryUnavailable as exc:
            raise DependencyUnavailable(UNAVAILABLE) from exc

    async def _refresh(self, tenant_id: UUID, agent_id: UUID) -> AgentProjection | None:
        """Pull the current agent from the registry into the projection."""
        item = await self._registry.get_agent(tenant_id, agent_id)
        if item is None:
            return None
        agent = from_registry(item)
        async with self._uow() as repo:
            await repo.upsert_projection(agent)
            return await repo.get_projection(tenant_id, agent_id)

    async def _visible_listing(
        self, repo: Repository, actor: Actor, listing_id: UUID, *, lock: bool = False
    ) -> tuple[Listing, AgentProjection]:
        listing = await repo.get_listing(actor.tenant_id, listing_id, lock=lock)
        agent = await repo.get_projection(actor.tenant_id, listing.agent_id) if listing else None
        if listing is None or agent is None or not discoverable(listing, agent, actor):
            raise NotFound(LISTING_NOT_FOUND)
        return listing, agent

    @staticmethod
    def _require_approval(gate: GateResult, action: str) -> None:
        if gate.allowed:
            return
        details = [{"field": "approval", "issue": gate.reason}]
        if gate.status == 503:
            raise DependencyUnavailable(
                f"Listing approval could not be verified; the {action} is denied.", details
            )
        raise Forbidden("This version has no approval to be listed.", details)

    async def _require_manage(self, actor: Actor, agent_id: UUID, missing: str) -> None:
        decision = await self._ask(actor, "manage", agent_id, None)
        if decision["decision"] == "allow":
            return
        if decision["reason"] in HIDDEN:
            raise NotFound(missing)
        raise Forbidden("You do not manage this agent in the registry.")

    # ---- discovery -----------------------------------------------------------------------

    async def search(
        self, actor: Actor, filters: ListingFilters, cursor: str | None, limit: int
    ) -> Page[tuple[Listing, AgentProjection]]:
        scope = f"listings:{actor.tenant_id}:{actor.user_id}"
        after = self._after(scope, cursor)
        async with self._uow() as repo:
            rows = await repo.search_listings(actor, filters, after, limit + 1)
        page = rows[:limit]
        next_cursor = None
        if len(rows) > limit:
            listing, agent = page[-1]
            next_cursor = self._cursors.encode(scope, [agent.name.lower(), str(listing.id)])
        return Page(page, next_cursor)

    def _dated_after(self, scope: str, cursor: str | None) -> tuple[datetime, UUID] | None:
        position = self._after(scope, cursor)
        if position is None:
            return None
        try:
            date = datetime.fromisoformat(position[0])
            if date.tzinfo is not None:
                return date, position[1]
        except ValueError:
            pass
        raise BadRequest("The cursor is invalid.") from None

    async def feed(
        self, actor: Actor, filters: ListingFilters, cursor: str | None, limit: int
    ) -> Page[tuple[Listing, AgentProjection, Engagement]]:
        scope = f"feed:{actor.tenant_id}:{actor.user_id}"
        after = self._dated_after(scope, cursor)
        async with self._uow() as repo:
            rows = await repo.feed_listings(actor, filters, after, limit + 1)
            page = rows[:limit]
            engagement = await repo.engagement(actor, [listing.id for listing, _ in page])
        next_cursor = None
        if len(rows) > limit:
            listing, _ = page[-1]
            next_cursor = self._cursors.encode(
                scope, [listing.published_at.isoformat(), str(listing.id)]
            )
        return Page(
            [(listing, agent, engagement[listing.id]) for listing, agent in page], next_cursor
        )

    async def like(self, actor: Actor, listing_id: UUID, liked: bool) -> Engagement:
        async with self._uow() as repo:
            await self._visible_listing(repo, actor, listing_id, lock=True)
            await repo.set_engagement(actor, listing_id, "like", liked)
            return (await repo.engagement(actor, [listing_id]))[listing_id]

    async def comments(
        self, actor: Actor, listing_id: UUID, cursor: str | None, limit: int
    ) -> Page[Comment]:
        scope = f"comments:{actor.tenant_id}:{actor.user_id}:{listing_id}"
        async with self._uow() as repo:
            await self._visible_listing(repo, actor, listing_id)
            rows = await repo.list_comments(
                actor.tenant_id, listing_id, self._dated_after(scope, cursor), limit + 1
            )
        page = rows[:limit]
        next_cursor = None
        if len(rows) > limit:
            last = page[-1]
            next_cursor = self._cursors.encode(scope, [last.created_at.isoformat(), str(last.id)])
        return Page(page, next_cursor)

    async def add_comment(self, actor: Actor, listing_id: UUID, body: str) -> Comment:
        comment = Comment(uuid4(), actor.user_id, body, self._clock())
        async with self._uow() as repo:
            await self._visible_listing(repo, actor, listing_id, lock=True)
            await repo.insert_comment(actor.tenant_id, listing_id, comment)
        return comment

    async def list_agents(
        self, actor: Actor, q: str | None, cursor: str | None, limit: int
    ) -> Page[tuple[AgentProjection, Listing | None]]:
        scope = f"agents:{actor.tenant_id}:{actor.user_id}"
        after = self._after(scope, cursor)
        async with self._uow() as repo:
            rows = await repo.list_viewable(actor, q, after, limit + 1)
        page = rows[:limit]
        next_cursor = None
        if len(rows) > limit:
            agent = page[-1][0]
            next_cursor = self._cursors.encode(scope, [agent.name.lower(), str(agent.agent_id)])
        return Page(page, next_cursor)

    async def get_listing(self, actor: Actor, listing_id: UUID) -> tuple[Listing, AgentProjection]:
        async with self._uow() as repo:
            listing = await repo.get_listing(actor.tenant_id, listing_id)
            agent = (
                await repo.get_projection(actor.tenant_id, listing.agent_id) if listing else None
            )
        if listing is None or agent is None or not can_inspect(listing, agent, actor):
            raise NotFound(LISTING_NOT_FOUND)
        return listing, agent

    async def get_version(
        self, actor: Actor, listing_id: UUID, number: int
    ) -> tuple[Listing, AgentProjection, dict[str, Any]]:
        async with self._uow() as repo:
            listing, agent = await self._visible_listing(repo, actor, listing_id)
        version = agent.version(number)
        pinned_elsewhere = listing.version is not None and listing.version != number
        if version is None or version["status"] != "published" or pinned_elsewhere:
            raise NotFound("Version not offered by this listing.")
        return listing, agent, version

    # ---- publication -----------------------------------------------------------------------

    async def publish(
        self, actor: Actor, agent_id: UUID, category: Category, version: int | None
    ) -> tuple[Listing, AgentProjection, bool]:
        await self._require_manage(actor, agent_id, AGENT_NOT_FOUND)
        try:
            agent = await self._refresh(actor.tenant_id, agent_id)
        except RegistryUnavailable as exc:
            raise DependencyUnavailable(UNAVAILABLE) from exc
        if agent is None:
            raise NotFound(AGENT_NOT_FOUND)
        if agent.kind == "assistant":
            raise Conflict("AI assistants cannot be listed in Marketplace.")
        if agent.lifecycle not in LAUNCHABLE:
            raise Conflict(f"A {agent.lifecycle} agent cannot be listed.")
        offered = version if version is not None else agent.latest_version
        candidate = agent.version(offered) if offered is not None else None
        if candidate is None or candidate["status"] != "published":
            if version is None:
                raise Conflict("The agent has no published version to list.")
            raise Conflict(
                "Only published versions can be listed.",
                [{"field": "version", "issue": "not a published version"}],
            )
        gate = await self._approvals.check_listing(
            actor.tenant_id, agent_id, candidate["version"], candidate["digest"]
        )
        self._require_approval(gate, "listing")
        if gate.required:
            # Approvals bind to one exact version, so an approved listing never floats to a newer one.
            version = candidate["version"]
        now = self._clock()
        async with self._uow() as repo:
            listing = await repo.get_listing_for_agent(actor.tenant_id, agent_id, lock=True)
            created = listing is None
            if listing is None:
                listing = Listing(
                    id=uuid4(),
                    tenant_id=actor.tenant_id,
                    agent_id=agent_id,
                    status=ListingStatus.PUBLISHED,
                    category=category,
                    version=version,
                    published_by=actor.user_id,
                    published_at=now,
                    updated_at=now,
                )
                await repo.insert_listing(listing)
            else:
                listing.status = ListingStatus.PUBLISHED
                listing.category = category
                listing.version = version
                listing.published_by = actor.user_id
                listing.published_at = now
                listing.updated_at = now
                listing.withdrawn_by = None
                listing.withdrawn_at = None
                listing.withdrawal_reason = None
                await repo.save_listing(listing)
        _log.info(
            "listing published",
            extra={"fields": {"listing_id": str(listing.id), "agent_id": str(agent_id)}},
        )
        return listing, agent, created

    async def withdraw(self, actor: Actor, listing_id: UUID) -> tuple[Listing, AgentProjection]:
        async with self._uow() as repo:
            listing = await repo.get_listing(actor.tenant_id, listing_id)
            agent = (
                await repo.get_projection(actor.tenant_id, listing.agent_id) if listing else None
            )
        if listing is None or agent is None or not can_view(agent, actor):
            raise NotFound(LISTING_NOT_FOUND)
        await self._require_manage(actor, listing.agent_id, LISTING_NOT_FOUND)
        async with self._uow() as repo:
            current = await repo.get_listing(actor.tenant_id, listing_id, lock=True)
            if current is None:
                raise NotFound(LISTING_NOT_FOUND)
            if current.status is ListingStatus.PUBLISHED:
                now = self._clock()
                current.status = ListingStatus.WITHDRAWN
                current.withdrawn_by = actor.user_id
                current.withdrawn_at = now
                current.updated_at = now
                current.withdrawal_reason = WithdrawalReason.MANUAL
                await repo.save_listing(current)
        return current, agent

    # ---- launch ----------------------------------------------------------------------------

    async def launch(self, actor: Actor, listing_id: UUID, requested: int | None) -> LaunchHandoff:
        async with self._uow() as repo:
            listing, agent = await self._visible_listing(repo, actor, listing_id)
        if listing.version is not None and requested not in (None, listing.version):
            raise Conflict(
                f"This listing offers version {listing.version} only.",
                [{"field": "version", "issue": "not offered by this listing"}],
            )
        version = requested if requested is not None else listing.version
        decision = await self._ask(actor, "launch", listing.agent_id, version)
        if decision["decision"] != "allow":
            reason = str(decision["reason"])
            _log.info(
                "launch denied by registry",
                extra={"fields": {"listing_id": str(listing.id), "reason": reason}},
            )
            try:
                await self._refresh(actor.tenant_id, listing.agent_id)
            except RegistryUnavailable:
                _log.warning("projection refresh failed after denial")
            if reason in HIDDEN:
                raise NotFound(LISTING_NOT_FOUND)
            raise Conflict(
                "This version cannot be launched.", [{"field": "version", "issue": reason}]
            )
        version, digest = int(decision["version"]), str(decision["digest"])
        # A listing approval can be revoked after publication: check it again for this exact version.
        gate = await self._approvals.check_listing(
            actor.tenant_id, listing.agent_id, version, digest
        )
        if not gate.allowed:
            _log.info(
                "launch denied by approval gate",
                extra={"fields": {"listing_id": str(listing.id), "reason": gate.reason}},
            )
        self._require_approval(gate, "launch")
        async with self._uow() as repo:
            await self._visible_listing(repo, actor, listing_id, lock=True)
            await repo.set_engagement(actor, listing_id, "adoption", True)
        return LaunchHandoff(
            listing=listing,
            agent=agent,
            version=version,
            digest=digest,
            kind=str(decision["kind"]),
            authorized_at=self._clock(),
            endpoint=decision.get("endpoint"),
        )
