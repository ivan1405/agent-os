from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    StrictStr,
    StringConstraints,
)

Decision = Literal["active", "none", "expired", "suspended", "revoked"]
EntitlementName = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9-]{0,62}$")]
PlanId = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9-]{0,62}$")]
LimitName = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
LimitValue = Annotated[
    StrictStr | StrictInt,
    Field(description="Non-negative decimal; money is a decimal string in USD."),
]
LimitsIn = Annotated[dict[LimitName, LimitValue], Field(max_length=32)]
Reason = Annotated[str | None, Field(default=None, max_length=500)]


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PlanBody(Request):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)
    entitlements: list[EntitlementName] = Field(default_factory=list, max_length=64)
    limits: LimitsIn = Field(default_factory=dict)


class PlanCreate(PlanBody):
    id: PlanId


class GrantCreate(Request):
    tenant_id: UUID
    module: EntitlementName = Field(
        description="Licensable module, named by its catalog entitlement (the module id)."
    )
    plan_id: PlanId | None = None
    valid_from: AwareDatetime | None = None
    valid_until: AwareDatetime | None = None
    limits: LimitsIn = Field(default_factory=dict)
    reason: Reason = None


class GrantUpdate(Request):
    """Only the fields present change; `null` clears a validity bound or the plan."""

    plan_id: PlanId | None = None
    valid_from: AwareDatetime | None = None
    valid_until: AwareDatetime | None = None
    limits: LimitsIn | None = None
    reason: Reason = None


class StatusChange(Request):
    reason: Reason = None


class Reactivation(Request):
    reason: Reason = None
    valid_until: AwareDatetime | None = Field(
        default=None, description="New end of validity; required when the grant has expired."
    )


class ModuleOut(BaseModel):
    id: str
    name: str
    entitlement: str
    description: str


class PlanOut(BaseModel):
    id: str
    name: str
    description: str
    entitlements: list[str]
    limits: dict[str, str]
    created_at: datetime
    updated_at: datetime


class PlanRef(BaseModel):
    id: str
    name: str


class GrantOut(BaseModel):
    id: UUID
    tenant_id: UUID
    entitlement: str
    plan_id: str | None
    status: Decision = Field(description="Effective status at the time of the response.")
    valid_from: datetime | None
    valid_until: datetime | None
    limits: dict[str, str]
    reason: str | None
    created_at: datetime
    updated_at: datetime
    created_by: str
    updated_by: str


class GrantPage(BaseModel):
    items: list[GrantOut]
    next_cursor: str | None


class AuditOut(BaseModel):
    id: UUID
    occurred_at: datetime
    actor: str
    action: str
    tenant_id: UUID | None
    grant_id: UUID | None
    plan_id: str | None
    entitlement: str | None
    from_status: str | None
    to_status: str | None
    reason: str | None
    details: dict[str, object]


class AuditPage(BaseModel):
    items: list[AuditOut]
    next_cursor: str | None


class TenantModuleOut(BaseModel):
    entitlement: str
    name: str
    status: Decision
    valid_from: datetime | None
    valid_until: datetime | None
    limits: dict[str, str]
    plan: PlanRef | None


class TenantLicenseOut(BaseModel):
    tenant_id: UUID
    modules: list[TenantModuleOut]


class EntitlementDecisionOut(BaseModel):
    """contracts/auth/README.md: consumed unchanged by agentos_auth.EntitlementClient."""

    status: Decision
    valid_until: datetime | None
    limits: dict[str, str]


class TenantDecisionsOut(BaseModel):
    tenant_id: UUID
    entitlements: dict[str, EntitlementDecisionOut]


class ErrorDetail(BaseModel):
    field: str | None = None
    issue: str


class ErrorBody(BaseModel):
    code: str
    message: str
    correlation_id: str | None = None
    details: list[ErrorDetail] = Field(default_factory=list)


class ErrorOut(BaseModel):
    error: ErrorBody
