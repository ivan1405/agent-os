from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

Role = Literal["viewer", "builder", "admin"]
ApprovableAction = Literal["agent.distribute", "agent.execute", "agent.list"]
ROLES: tuple[Role, ...] = ("viewer", "builder", "admin")


@dataclass(frozen=True, slots=True)
class User:
    id: UUID
    email: str
    name: str
    platform_operator: bool
    password_hash: str
    disabled: bool


@dataclass(frozen=True, slots=True)
class Tenant:
    id: UUID
    slug: str
    name: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class Membership:
    tenant_id: UUID
    tenant_slug: str
    tenant_name: str
    role: Role


@dataclass(frozen=True, slots=True)
class Member:
    user_id: UUID
    email: str
    name: str
    role: Role
    joined_at: datetime


@dataclass(frozen=True, slots=True)
class TenantSummary:
    id: UUID
    slug: str
    name: str
    member_count: int
    created_at: datetime


@dataclass(frozen=True, slots=True)
class Session:
    id: UUID
    user_id: UUID
    tenant_id: UUID | None
    expires_at: datetime
    revoked_at: datetime | None

    def active(self, now: datetime) -> bool:
        return self.revoked_at is None and now < self.expires_at


@dataclass(frozen=True, slots=True)
class RefreshToken:
    id: UUID
    session: Session
    used_at: datetime | None
