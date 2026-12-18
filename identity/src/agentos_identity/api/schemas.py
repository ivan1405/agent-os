from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

Role = Literal["viewer", "builder", "admin"]
ApprovableAction = Literal["agent.distribute", "agent.execute", "agent.list"]


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LoginRequest(Request):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=1024)
    tenant_id: UUID | None = Field(
        default=None, description="Tenant to activate; defaults to the first membership."
    )


class SwitchTenantRequest(Request):
    tenant_id: UUID


class RoleUpdate(Request):
    role: Role


class ServiceTokenRequest(Request):
    service_id: str = Field(pattern=r"^[a-z][a-z0-9-]{1,39}$")
    secret: str = Field(min_length=1, max_length=512)


class TenantRef(BaseModel):
    id: UUID
    slug: str
    name: str
    role: Role


class UserOut(BaseModel):
    id: UUID
    email: str
    name: str
    platform_operator: bool


class SessionOut(BaseModel):
    """The refresh token is only ever set as the HttpOnly agentos_rt cookie."""

    access_token: str
    token_type: Literal["Bearer"] = "Bearer"  # noqa: S105 - token scheme, not a secret
    expires_in: int
    session_expires_at: datetime
    user: UserOut
    tenant: TenantRef | None


class SessionInfo(BaseModel):
    id: UUID
    expires_at: datetime


class MeOut(BaseModel):
    user: UserOut
    tenant: TenantRef | None
    memberships: list[TenantRef]
    session: SessionInfo


class MemberOut(BaseModel):
    user_id: UUID
    email: str
    name: str
    role: Role
    joined_at: datetime


class MemberPage(BaseModel):
    items: list[MemberOut]
    next_cursor: str | None


class TenantOut(BaseModel):
    id: UUID
    slug: str
    name: str
    member_count: int
    created_at: datetime


class TenantPage(BaseModel):
    items: list[TenantOut]
    next_cursor: str | None


class ServiceTokenOut(BaseModel):
    access_token: str
    token_type: Literal["Bearer"] = "Bearer"  # noqa: S105 - token scheme, not a secret
    expires_in: int


class Jwk(BaseModel):
    kty: Literal["OKP"]
    crv: Literal["Ed25519"]
    x: str
    kid: str
    use: Literal["sig"]
    alg: Literal["EdDSA"]


class Jwks(BaseModel):
    keys: list[Jwk]


class ErrorDetail(BaseModel):
    field: str
    issue: str


class ErrorInfo(BaseModel):
    code: str
    message: str
    correlation_id: str
    details: list[ErrorDetail] | None = None


class ErrorOut(BaseModel):
    error: ErrorInfo


class ApprovalRequirementsUpdate(Request):
    required_actions: list[ApprovableAction] = Field(max_length=3)


class ApprovalRequirementsOut(BaseModel):
    """Actions that need a governance approval in this tenant (brief section 6)."""

    tenant_id: UUID
    required_actions: list[ApprovableAction]
