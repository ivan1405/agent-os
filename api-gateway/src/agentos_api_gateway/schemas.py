from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

ReasonCode = Literal["available", "unavailable", "unlicensed", "forbidden"]


class PrincipalOut(BaseModel):
    user_id: UUID
    role: Literal["viewer", "builder", "admin"] | None
    platform_operator: bool


class ModuleCapabilityOut(BaseModel):
    id: str
    kind: Literal["core", "optional"]
    available: bool = Field(description="Deployed and passing its readiness check.")
    licensed: bool = Field(description="Core, or the tenant holds an active grant.")
    actions: list[str] = Field(description="Actions the caller may perform now.")
    reason: ReasonCode = Field(
        description="unavailable, then unlicensed, then forbidden (no permitted action), "
        "else available."
    )


class CapabilitiesOut(BaseModel):
    """contracts/auth/capabilities.example.json plus `reason` and `partial`."""

    tenant_id: UUID | None
    principal: PrincipalOut
    generated_at: datetime
    partial: bool = Field(
        description="Licensing could not answer; licensed modules report licensed false."
    )
    modules: list[ModuleCapabilityOut]


class ErrorDetail(BaseModel):
    field: str
    issue: str


class ErrorBody(BaseModel):
    code: str
    message: str
    correlation_id: str
    details: list[ErrorDetail] | None = None


class ErrorOut(BaseModel):
    """contracts/http/common/v1/components.yaml#/components/schemas/Error"""

    error: ErrorBody
