from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Any, cast
from uuid import UUID

from agentos_auth import Auth, InvalidTokenError, Principal
from agentos_auth.dependencies import bearer_token
from agentos_service_kit import ApiError
from agentos_service_kit.errors import error_body
from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import JSONResponse

from agentos_identity.adapters.keys import SigningKeys
from agentos_identity.api.cookies import (
    REFRESH_COOKIE,
    clear_session_cookies,
    set_session_cookies,
)
from agentos_identity.api.schemas import (
    ApprovalRequirementsOut,
    ApprovalRequirementsUpdate,
    ErrorOut,
    Jwks,
    LoginRequest,
    MemberOut,
    MemberPage,
    MeOut,
    RoleUpdate,
    ServiceTokenOut,
    ServiceTokenRequest,
    SessionInfo,
    SessionOut,
    SwitchTenantRequest,
    TenantOut,
    TenantPage,
    TenantRef,
    UserOut,
)
from agentos_identity.application.admin import Administration
from agentos_identity.application.auth import AuthService, IssuedTokens
from agentos_identity.application.service_tokens import ServiceTokenService
from agentos_identity.domain.models import Member, Membership, User

APPROVAL_CALLERS = frozenset({"distribution", "governance", "marketplace", "registry", "runtime"})


@dataclass(frozen=True)
class Services:
    auth: AuthService
    service_tokens: ServiceTokenService
    admin: Administration
    keys: SigningKeys
    secure_cookies: bool


def get_services(request: Request) -> Services:
    return cast(Services, request.app.state.services)


ServicesDep = Annotated[Services, Depends(get_services)]
Cursor = Annotated[str | None, Query(max_length=512, description="Opaque cursor from next_cursor.")]
Limit = Annotated[int, Query(ge=1, le=200)]


def errors(*statuses: int) -> dict[int | str, dict[str, Any]]:
    return {status: {"model": ErrorOut} for status in statuses}


def _user(user: User) -> UserOut:
    return UserOut(
        id=user.id, email=user.email, name=user.name, platform_operator=user.platform_operator
    )


def _tenant(membership: Membership | None) -> TenantRef | None:
    if membership is None:
        return None
    return TenantRef(
        id=membership.tenant_id,
        slug=membership.tenant_slug,
        name=membership.tenant_name,
        role=membership.role,
    )


def _member(member: Member) -> MemberOut:
    return MemberOut(
        user_id=member.user_id,
        email=member.email,
        name=member.name,
        role=member.role,
        joined_at=member.joined_at,
    )


def _session(issued: IssuedTokens) -> SessionOut:
    return SessionOut(
        access_token=issued.access_token,
        expires_in=issued.expires_in,
        session_expires_at=issued.session.expires_at,
        user=_user(issued.user),
        tenant=_tenant(issued.membership),
    )


def _rejected_session(exc: ApiError, *, secure: bool) -> JSONResponse:
    response = JSONResponse(error_body(exc.code, exc.message), status_code=exc.status)
    clear_session_cookies(response, secure=secure)
    return response


def build_router(auth: Auth) -> APIRouter:
    router = APIRouter()
    current_user = Annotated[Principal, Depends(auth.principal)]
    member_reader = Annotated[Principal, Depends(auth.require("identity.members.read"))]
    member_manager = Annotated[Principal, Depends(auth.require("identity.members.manage"))]
    tenant_reader = Annotated[Principal, Depends(auth.require("identity.tenants.read"))]
    approvals_reader = Annotated[Principal, Depends(auth.require("identity.approvals.read"))]
    approvals_manager = Annotated[Principal, Depends(auth.require("identity.approvals.manage"))]
    approval_callers = Annotated[Principal, Depends(auth.require_service(APPROVAL_CALLERS))]

    @router.post(
        "/api/v1/auth/login",
        operation_id="signIn",
        tags=["auth"],
        summary="Sign in with email and password",
        responses=errors(401, 404, 422, 429),
    )
    async def login(body: LoginRequest, response: Response, services: ServicesDep) -> SessionOut:
        issued = await services.auth.login(body.email, body.password, body.tenant_id)
        set_session_cookies(response, issued, secure=services.secure_cookies, now=datetime.now(UTC))
        return _session(issued)

    @router.post(
        "/api/v1/auth/refresh",
        operation_id="refreshSession",
        tags=["auth"],
        summary="Rotate the refresh cookie and issue a new access token",
        description="Presenting an already used refresh token revokes the whole session.",
        response_model=SessionOut,
        responses=errors(401),
    )
    async def refresh(request: Request, response: Response, services: ServicesDep) -> Response:
        raw = request.cookies.get(REFRESH_COOKIE)
        try:
            if not raw:
                raise ApiError(401, "unauthenticated", "Your session is invalid or expired.")
            issued = await services.auth.refresh(raw)
        except ApiError as exc:
            if exc.status != 401:
                raise
            return _rejected_session(exc, secure=services.secure_cookies)
        body = JSONResponse(_session(issued).model_dump(mode="json"))
        set_session_cookies(body, issued, secure=services.secure_cookies, now=datetime.now(UTC))
        return body

    @router.post(
        "/api/v1/auth/logout",
        operation_id="signOut",
        tags=["auth"],
        summary="Revoke the current session and clear cookies",
        status_code=204,
        response_class=Response,
    )
    async def logout(request: Request, services: ServicesDep) -> Response:
        principal: Principal | None = None
        token = bearer_token(request)
        if token:
            try:
                principal = await auth.verifier.verify(token)
            except InvalidTokenError:
                principal = None
        await services.auth.logout(request.cookies.get(REFRESH_COOKIE), principal)
        response = Response(status_code=204)
        clear_session_cookies(response, secure=services.secure_cookies)
        return response

    @router.post(
        "/api/v1/auth/switch-tenant",
        operation_id="switchTenant",
        tags=["auth"],
        summary="Activate another tenant the user belongs to",
        responses=errors(401, 403, 404, 422),
    )
    async def switch_tenant(
        body: SwitchTenantRequest,
        response: Response,
        principal: current_user,
        services: ServicesDep,
    ) -> SessionOut:
        issued = await services.auth.switch_tenant(principal, body.tenant_id)
        set_session_cookies(response, issued, secure=services.secure_cookies, now=datetime.now(UTC))
        return _session(issued)

    @router.get(
        "/api/v1/me",
        operation_id="getMe",
        tags=["me"],
        summary="The signed-in user, the active tenant and all memberships",
        responses=errors(401, 403),
    )
    async def me(principal: current_user, services: ServicesDep) -> MeOut:
        profile = await services.auth.profile(principal)
        return MeOut(
            user=_user(profile.user),
            tenant=_tenant(profile.active),
            memberships=[
                cast(TenantRef, _tenant(membership)) for membership in profile.memberships
            ],
            session=SessionInfo(id=profile.session.id, expires_at=profile.session.expires_at),
        )

    @router.get(
        "/api/v1/identity/members",
        operation_id="listMembers",
        tags=["members"],
        summary="Members of the active tenant",
        responses=errors(400, 401, 403),
    )
    async def members(
        principal: member_reader, services: ServicesDep, cursor: Cursor = None, limit: Limit = 50
    ) -> MemberPage:
        page = await services.admin.members(principal, cursor, limit)
        return MemberPage(
            items=[_member(item) for item in page.items], next_cursor=page.next_cursor
        )

    @router.put(
        "/api/v1/identity/members/{user_id}",
        operation_id="changeMemberRole",
        tags=["members"],
        summary="Change the role of a member of the active tenant",
        responses=errors(401, 403, 404, 409, 422),
    )
    async def change_role(
        user_id: UUID, body: RoleUpdate, principal: member_manager, services: ServicesDep
    ) -> MemberOut:
        return _member(await services.admin.change_role(principal, user_id, body.role))

    @router.get(
        "/api/v1/identity/tenants",
        operation_id="listTenants",
        tags=["tenants"],
        summary="Every tenant on the platform (platform operator)",
        responses=errors(400, 401, 403),
    )
    async def tenants(
        _: tenant_reader, services: ServicesDep, cursor: Cursor = None, limit: Limit = 50
    ) -> TenantPage:
        page = await services.admin.tenants(cursor, limit)
        return TenantPage(
            items=[
                TenantOut(
                    id=item.id,
                    slug=item.slug,
                    name=item.name,
                    member_count=item.member_count,
                    created_at=item.created_at,
                )
                for item in page.items
            ],
            next_cursor=page.next_cursor,
        )

    @router.get(
        "/internal/v1/jwks",
        operation_id="getJwks",
        tags=["internal"],
        summary="Public signing keys for verifying access and service tokens",
    )
    async def jwks(services: ServicesDep) -> Jwks:
        return Jwks.model_validate(services.keys.jwks())

    @router.post(
        "/internal/v1/service-tokens",
        operation_id="issueServiceToken",
        tags=["internal"],
        summary="Exchange a module's service secret for a short-lived service token",
        responses=errors(401, 422, 503),
    )
    async def service_tokens(body: ServiceTokenRequest, services: ServicesDep) -> ServiceTokenOut:
        token, expires_in = services.service_tokens.issue(body.service_id, body.secret)
        return ServiceTokenOut(access_token=token, expires_in=expires_in)

    @router.get(
        "/api/v1/tenants/current/approval-requirements",
        operation_id="getCurrentTenantApprovalRequirements",
        tags=["tenants"],
        summary="Actions that require a governance approval in the active tenant",
        responses=errors(401, 403),
    )
    async def read_approval_requirements(
        principal: approvals_reader, services: ServicesDep
    ) -> ApprovalRequirementsOut:
        tenant_id, actions = await services.admin.approval_requirements(principal)
        return ApprovalRequirementsOut.model_validate(
            {"tenant_id": tenant_id, "required_actions": actions}
        )

    @router.put(
        "/api/v1/tenants/current/approval-requirements",
        operation_id="setCurrentTenantApprovalRequirements",
        tags=["tenants"],
        summary="Replace the actions that require a governance approval in the active tenant",
        responses=errors(401, 403, 422),
    )
    async def update_approval_requirements(
        body: ApprovalRequirementsUpdate, principal: approvals_manager, services: ServicesDep
    ) -> ApprovalRequirementsOut:
        tenant_id, actions = await services.admin.set_approval_requirements(
            principal, body.required_actions
        )
        return ApprovalRequirementsOut.model_validate(
            {"tenant_id": tenant_id, "required_actions": actions}
        )

    @router.get(
        "/internal/v1/tenants/{tenant_id}/approval-requirements",
        operation_id="getTenantApprovalRequirements",
        tags=["internal"],
        summary="A tenant's approval requirements, for governance and the modules it gates",
        responses=errors(401, 403, 404),
    )
    async def tenant_approval_requirements(
        tenant_id: UUID, _: approval_callers, services: ServicesDep
    ) -> ApprovalRequirementsOut:
        actions = await services.admin.tenant_approval_requirements(tenant_id)
        return ApprovalRequirementsOut.model_validate(
            {"tenant_id": tenant_id, "required_actions": actions}
        )

    return router
