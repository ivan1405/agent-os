"""Governance revocations: a revoked `agent.list` approval withdraws the listing that offers
exactly that version, so the listing leaves discovery before anyone tries to launch it."""

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from agentos_messaging import EventEnvelope

from agentos_marketplace.application.events import CONSUMER
from agentos_marketplace.application.ports import UnitOfWork
from agentos_marketplace.domain.model import (
    AgentProjection,
    Listing,
    ListingStatus,
    WithdrawalReason,
)

_log = logging.getLogger("agentos.marketplace.revocations")
LIST_ACTION = "agent.list"
GENERAL_SCOPE = "general"


def _utcnow() -> datetime:
    return datetime.now(UTC)


def offers_approved_version(
    listing: Listing, agent: AgentProjection | None, agent_version: int, digest: str | None
) -> bool:
    """True when the listing offers the version (and content digest) the approval covered."""
    number = listing.version if listing.version is not None else (agent and agent.latest_version)
    if number != agent_version:
        return False
    offered = agent.version(number) if agent is not None else None
    return digest is None or offered is None or offered.get("digest") == digest


class ApprovalRevocationHandler:
    def __init__(self, uow: UnitOfWork, clock: Callable[[], datetime] = _utcnow) -> None:
        self._uow = uow
        self._clock = clock

    async def __call__(self, envelope: EventEnvelope) -> None:
        data: dict[str, Any] = envelope.data
        async with self._uow() as repo:
            if not await repo.claim(envelope, CONSUMER):
                return
            # `action` is optional (approval.decided 1.1); without it the launch gate still applies.
            if data.get("decision") != "revoked" or data.get("action") != LIST_ACTION:
                return
            # Listings are approved for the general scope; a channel-scoped revocation leaves it valid.
            if data.get("scope", GENERAL_SCOPE) != GENERAL_SCOPE:
                return
            agent_id = UUID(str(data["agent_id"]))
            listing = await repo.get_listing_for_agent(envelope.tenant_id, agent_id, lock=True)
            if listing is None or listing.status is not ListingStatus.PUBLISHED:
                return
            agent = await repo.get_projection(envelope.tenant_id, agent_id)
            if not offers_approved_version(
                listing, agent, int(data["agent_version"]), data.get("digest")
            ):
                return
            now = self._clock()
            listing.status = ListingStatus.WITHDRAWN
            listing.withdrawn_by = UUID(str(data["decided_by"]))
            listing.withdrawn_at = now
            listing.updated_at = now
            listing.withdrawal_reason = WithdrawalReason.APPROVAL_REVOKED
            await repo.save_listing(listing)
        _log.info(
            "listing withdrawn after approval revocation",
            extra={"fields": {"listing_id": str(listing.id), "approval_id": data["approval_id"]}},
        )
