"""Public routes under /api/v1/marketplace (gateway-exposed, user tokens, licensed)."""

from collections.abc import Awaitable, Callable
from typing import Annotated, Any
from uuid import UUID

from agentos_auth import Auth, Principal
from fastapi import APIRouter, Depends, Path, Query, Request, Response, status

from agentos_marketplace.api import schemas
from agentos_marketplace.api.serializers import (
    handoff_out,
    listable_agent,
    listing_detail,
    listing_out,
    version_out,
)
from agentos_marketplace.application.ports import ListingFilters
from agentos_marketplace.application.service import MarketplaceService
from agentos_marketplace.domain.model import Actor, Category
from agentos_marketplace.domain.social import Comment, Engagement

REPLAY = "Idempotent replay: the resource the original request created."

PREFIX = "/api/v1/marketplace"
Limit = Annotated[int, Query(ge=1, le=100)]
Cursor = Annotated[str | None, Query(max_length=512)]


def get_service(request: Request) -> MarketplaceService:
    service: MarketplaceService = request.app.state.service
    return service


Service = Annotated[MarketplaceService, Depends(get_service)]


def actor_for(auth: Auth, action: str) -> Callable[[Request], Awaitable[Actor]]:
    require = auth.require(action)

    async def dependency(request: Request) -> Actor:
        principal: Principal = await require(request)
        assert principal.tenant_id is not None and principal.role is not None
        return Actor(principal.tenant_id, principal.user_id, principal.role)

    return dependency


def marketplace_router(auth: Auth) -> APIRouter:
    router = APIRouter(prefix=PREFIX, tags=["marketplace"])
    Reader = Annotated[Actor, Depends(actor_for(auth, "marketplace.listings.read"))]
    Manager = Annotated[Actor, Depends(actor_for(auth, "marketplace.listings.manage"))]
    Launcher = Annotated[Actor, Depends(actor_for(auth, "marketplace.listings.launch"))]
    Participant = Annotated[Actor, Depends(actor_for(auth, "marketplace.community.participate"))]

    @router.get("/feed", response_model=schemas.FeedPage, operation_id="getCommunityFeed")
    async def community_feed(
        service: Service,
        actor: Reader,
        q: Annotated[str | None, Query(max_length=120)] = None,
        team: Annotated[str | None, Query(max_length=80)] = None,
        category: Category | None = None,
        kind: Annotated[str | None, Query(pattern="^(native|external|partner)$")] = None,
        limit: Limit = 25,
        cursor: Cursor = None,
    ) -> dict[str, Any]:
        page = await service.feed(
            actor, ListingFilters(q=q, team=team, category=category, kind=kind), cursor, limit
        )
        return {
            "items": [
                {**listing_out(listing, agent, actor), "engagement": engagement}
                for listing, agent, engagement in page.items
            ],
            "next_cursor": page.next_cursor,
        }

    @router.put(
        "/listings/{listing_id}/like",
        response_model=schemas.EngagementOut,
        operation_id="setListingLike",
    )
    async def set_listing_like(
        listing_id: UUID, body: schemas.SetLikeRequest, service: Service, actor: Participant
    ) -> Engagement:
        return await service.like(actor, listing_id, body.liked)

    @router.get(
        "/listings/{listing_id}/comments",
        response_model=schemas.CommentPage,
        operation_id="listListingComments",
    )
    async def list_comments(
        listing_id: UUID, service: Service, actor: Reader, limit: Limit = 25, cursor: Cursor = None
    ) -> dict[str, Any]:
        page = await service.comments(actor, listing_id, cursor, limit)
        return {"items": page.items, "next_cursor": page.next_cursor}

    @router.post(
        "/listings/{listing_id}/comments",
        response_model=schemas.CommentOut,
        status_code=201,
        operation_id="createListingComment",
    )
    async def create_comment(
        listing_id: UUID, body: schemas.CreateCommentRequest, service: Service, actor: Participant
    ) -> Comment:
        return await service.add_comment(actor, listing_id, body.body)

    @router.get("/listings", response_model=schemas.ListingPage)
    async def search_listings(
        service: Service,
        actor: Reader,
        q: Annotated[str | None, Query(max_length=120)] = None,
        team: Annotated[str | None, Query(max_length=80)] = None,
        category: Category | None = None,
        provider: Annotated[str | None, Query(max_length=120)] = None,
        kind: Annotated[str | None, Query(pattern="^(native|external|partner)$")] = None,
        limit: Limit = 25,
        cursor: Cursor = None,
    ) -> dict[str, Any]:
        filters = ListingFilters(q, team, category, provider, kind)
        page = await service.search(actor, filters, cursor, limit)
        return {
            "items": [listing_out(listing, agent, actor) for listing, agent in page.items],
            "next_cursor": page.next_cursor,
        }

    @router.post(
        "/listings",
        response_model=schemas.ListingDetailOut,
        status_code=201,
        responses={200: {"model": schemas.ListingDetailOut, "description": REPLAY}},
    )
    async def publish_listing(
        body: schemas.PublishListingRequest, service: Service, actor: Manager, response: Response
    ) -> dict[str, Any]:
        listing, agent, created = await service.publish(
            actor, body.agent_id, body.category, body.version
        )
        response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
        response.headers["Location"] = f"{PREFIX}/listings/{listing.id}"
        return listing_detail(listing, agent, actor)

    @router.get("/listings/{listing_id}", response_model=schemas.ListingDetailOut)
    async def get_listing(listing_id: UUID, service: Service, actor: Reader) -> dict[str, Any]:
        listing, agent = await service.get_listing(actor, listing_id)
        return listing_detail(listing, agent, actor)

    @router.post("/listings/{listing_id}/withdraw", response_model=schemas.ListingDetailOut)
    async def withdraw_listing(
        listing_id: UUID, service: Service, actor: Manager
    ) -> dict[str, Any]:
        listing, agent = await service.withdraw(actor, listing_id)
        return listing_detail(listing, agent, actor)

    @router.get("/listings/{listing_id}/versions/{version}", response_model=schemas.VersionOut)
    async def get_version(
        listing_id: UUID,
        version: Annotated[int, Path(ge=1)],
        service: Service,
        actor: Reader,
    ) -> dict[str, Any]:
        _, _, found = await service.get_version(actor, listing_id, version)
        return version_out(found)

    @router.post("/listings/{listing_id}/launch", response_model=schemas.LaunchHandoffOut)
    async def launch(
        listing_id: UUID,
        service: Service,
        actor: Launcher,
        body: schemas.LaunchRequest | None = None,
    ) -> dict[str, Any]:
        handoff = await service.launch(actor, listing_id, body.version if body else None)
        return handoff_out(handoff)

    @router.get("/agents", response_model=schemas.ListableAgentPage)
    async def list_agents(
        service: Service,
        actor: Reader,
        q: Annotated[str | None, Query(max_length=120)] = None,
        limit: Limit = 25,
        cursor: Cursor = None,
    ) -> dict[str, Any]:
        page = await service.list_agents(actor, q, cursor, limit)
        return {
            "items": [listable_agent(agent, listing) for agent, listing in page.items],
            "next_cursor": page.next_cursor,
        }

    return router
