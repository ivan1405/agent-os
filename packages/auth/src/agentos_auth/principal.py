from dataclasses import dataclass
from typing import Literal
from uuid import UUID

Role = Literal["viewer", "builder", "admin"]
MinRole = Literal["viewer", "builder", "admin", "operator"]
ROLE_RANK: dict[str, int] = {"viewer": 1, "builder": 2, "admin": 3}


@dataclass(frozen=True, slots=True)
class Principal:
    """The verified caller of a request: a signed-in user in one active tenant, or a service."""

    subject: str
    kind: Literal["user", "service"]
    tenant_id: UUID | None = None
    role: Role | None = None
    platform_operator: bool = False
    session_id: UUID | None = None

    @property
    def user_id(self) -> UUID:
        if self.kind != "user":
            raise ValueError("service principals have no user id")
        return UUID(self.subject)

    @property
    def service_id(self) -> str:
        if self.kind != "service":
            raise ValueError("user principals have no service id")
        return self.subject.removeprefix("service:")

    def satisfies(self, min_role: MinRole) -> bool:
        if self.kind != "user":
            return False
        if min_role == "operator":
            return self.platform_operator
        if self.role is None or self.tenant_id is None:
            return False
        return ROLE_RANK[self.role] >= ROLE_RANK[min_role]
