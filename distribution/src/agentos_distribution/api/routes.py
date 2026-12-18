from uuid import UUID

from agentos_auth import Auth, Principal
from fastapi import APIRouter, Depends, Query, Response, status

from agentos_distribution.api.mcp import MCP_PATH, TOOLS
from agentos_distribution.api.schemas import (
    AuditOut,
    AuditPage,
    ChannelCreate,
    ChannelDetailOut,
    ChannelEvidenceOut,
    ChannelOut,
    ChannelPage,
    ChannelTypeOut,
    ChannelUpdate,
    ConnectionTestRequest,
    CredentialCreate,
    CredentialOut,
    CredentialPage,
    EndpointOut,
    EvidenceOut,
    IssuedCredentialOut,
    PublicationRequest,
)
from agentos_distribution.application.channel_service import ChannelService
from agentos_distribution.domain.catalog import PROFILES
from agentos_distribution.settings import Settings


def build_router(auth: Auth, channels: ChannelService, settings: Settings) -> APIRouter:
    router = APIRouter(prefix="/api/v1/distribution", tags=["distribution"])
    read = auth.require("distribution.channels.read")
    manage = auth.require("distribution.channels.manage")
    credentials_admin = auth.require("distribution.credentials.manage")
    auditor = auth.require("distribution.audit.read")

    @router.get("/endpoint", operation_id="getMcpEndpoint", response_model=EndpointOut)
    async def endpoint(_: Principal = Depends(read)) -> EndpointOut:
        return EndpointOut(
            mcp_path=MCP_PATH,
            gateway_mcp_url=settings.public_mcp_url,
            credential_headers=["Authorization: Bearer <credential>", "X-API-Key: <credential>"],
            tools=list(TOOLS),
            local_credentials=settings.local_credentials,
            external_calls=settings.external_calls,
        )

    @router.get(
        "/channel-types", operation_id="listChannelTypes", response_model=list[ChannelTypeOut]
    )
    async def channel_types(_: Principal = Depends(read)) -> list[ChannelTypeOut]:
        return [ChannelTypeOut.of(profile) for profile in PROFILES.values()]

    @router.get("/channels", operation_id="listChannels", response_model=ChannelPage)
    async def list_channels(
        principal: Principal = Depends(read),
        agent_id: UUID | None = None,
        cursor: str | None = Query(default=None, max_length=1024),
        limit: int = Query(default=50, ge=1, le=100),
    ) -> ChannelPage:
        page = await channels.list_channels(
            principal, cursor=cursor, limit=limit, agent_id=agent_id
        )
        return ChannelPage(
            items=[ChannelOut.of(c) for c in page.items], next_cursor=page.next_cursor
        )

    @router.post(
        "/channels",
        operation_id="createChannel",
        response_model=ChannelOut,
        status_code=status.HTTP_201_CREATED,
    )
    async def create_channel(
        body: ChannelCreate, principal: Principal = Depends(manage)
    ) -> ChannelOut:
        channel = await channels.create(
            principal,
            channel_type=body.type,
            agent_id=body.agent_id,
            agent_version=body.agent_version,
            display_name=body.display_name,
            public_mcp_url=body.public_mcp_url,
        )
        return ChannelOut.of(channel)

    @router.get(
        "/channels/{channel_id}", operation_id="getChannel", response_model=ChannelDetailOut
    )
    async def get_channel(
        channel_id: UUID, principal: Principal = Depends(read)
    ) -> ChannelDetailOut:
        detail = await channels.detail(principal, channel_id)
        return ChannelDetailOut(
            **ChannelOut.of(detail.channel).model_dump(),
            profile=ChannelTypeOut.of(detail.profile),
            evidence=[EvidenceOut.of(record) for record in detail.evidence],
        )

    @router.patch("/channels/{channel_id}", operation_id="updateChannel", response_model=ChannelOut)
    async def update_channel(
        channel_id: UUID, body: ChannelUpdate, principal: Principal = Depends(manage)
    ) -> ChannelOut:
        channel = await channels.update(
            principal,
            channel_id,
            display_name=body.display_name,
            public_mcp_url=body.public_mcp_url,
            public_mcp_url_set="public_mcp_url" in body.model_fields_set,
        )
        return ChannelOut.of(channel)

    @router.post(
        "/channels/{channel_id}/tests",
        operation_id="testChannel",
        response_model=ChannelEvidenceOut,
    )
    async def test_channel(
        channel_id: UUID, body: ConnectionTestRequest, principal: Principal = Depends(manage)
    ) -> ChannelEvidenceOut:
        channel, record = await channels.test(principal, channel_id, body.target)
        return ChannelEvidenceOut(channel=ChannelOut.of(channel), evidence=EvidenceOut.of(record))

    @router.post(
        "/channels/{channel_id}/publication",
        operation_id="recordChannelPublication",
        response_model=ChannelEvidenceOut,
    )
    async def record_publication(
        channel_id: UUID, body: PublicationRequest, principal: Principal = Depends(manage)
    ) -> ChannelEvidenceOut:
        channel, record = await channels.record_publication(
            principal, channel_id, body.reference_url
        )
        return ChannelEvidenceOut(channel=ChannelOut.of(channel), evidence=EvidenceOut.of(record))

    @router.post(
        "/channels/{channel_id}/disable", operation_id="disableChannel", response_model=ChannelOut
    )
    async def disable_channel(
        channel_id: UUID, principal: Principal = Depends(manage)
    ) -> ChannelOut:
        return ChannelOut.of(await channels.disable(principal, channel_id))

    @router.post(
        "/channels/{channel_id}/enable", operation_id="enableChannel", response_model=ChannelOut
    )
    async def enable_channel(
        channel_id: UUID, principal: Principal = Depends(manage)
    ) -> ChannelOut:
        return ChannelOut.of(await channels.enable(principal, channel_id))

    @router.post(
        "/channels/{channel_id}/revoke", operation_id="revokeChannel", response_model=ChannelOut
    )
    async def revoke_channel(
        channel_id: UUID, principal: Principal = Depends(manage)
    ) -> ChannelOut:
        return ChannelOut.of(await channels.revoke(principal, channel_id))

    @router.get("/credentials", operation_id="listCredentials", response_model=CredentialPage)
    async def list_credentials(
        principal: Principal = Depends(credentials_admin),
        cursor: str | None = Query(default=None, max_length=1024),
        limit: int = Query(default=50, ge=1, le=100),
    ) -> CredentialPage:
        page = await channels.credentials(principal, cursor=cursor, limit=limit)
        return CredentialPage(
            items=[CredentialOut.of(c) for c in page.items], next_cursor=page.next_cursor
        )

    @router.post(
        "/credentials",
        operation_id="issueCredential",
        response_model=IssuedCredentialOut,
        status_code=status.HTTP_201_CREATED,
    )
    async def issue_credential(
        body: CredentialCreate,
        response: Response,
        principal: Principal = Depends(credentials_admin),
    ) -> IssuedCredentialOut:
        issued = await channels.issue_credential(
            principal, name=body.name, channel_id=body.channel_id, ttl_days=body.ttl_days
        )
        response.headers["Cache-Control"] = "no-store"
        return IssuedCredentialOut(
            **CredentialOut.of(issued.credential).model_dump(), token=issued.token
        )

    @router.post(
        "/credentials/{credential_id}/revoke",
        operation_id="revokeCredential",
        response_model=CredentialOut,
    )
    async def revoke_credential(
        credential_id: UUID, principal: Principal = Depends(credentials_admin)
    ) -> CredentialOut:
        return CredentialOut.of(await channels.revoke_credential(principal, credential_id))

    @router.get("/audit", operation_id="listAuditEvents", response_model=AuditPage)
    async def audit_trail(
        principal: Principal = Depends(auditor),
        action: str | None = Query(default=None, max_length=60),
        cursor: str | None = Query(default=None, max_length=1024),
        limit: int = Query(default=50, ge=1, le=100),
    ) -> AuditPage:
        page = await channels.audit_trail(principal, cursor=cursor, limit=limit, action=action)
        return AuditPage(items=[AuditOut.of(a) for a in page.items], next_cursor=page.next_cursor)

    return router
