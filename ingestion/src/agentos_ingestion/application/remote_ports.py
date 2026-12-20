"""Remote reports are aggregate snapshots, never transcript or per-call records."""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Protocol


@dataclass(frozen=True, slots=True)
class RemoteReport:
    start_day: date
    end_day: date
    models: tuple[str, ...]
    input_tokens: int | None = None
    output_tokens: int | None = None
    requests: int | None = None
    active_users: int | None = None
    usd: Decimal | None = None

    def checkpoint(self) -> dict[str, object]:
        return {
            "start_day": self.start_day.isoformat(),
            "end_day": self.end_day.isoformat(),
            "models": list(self.models),
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "requests": self.requests,
            "active_users": self.active_users,
            "usd_amount": format(self.usd, "f") if self.usd is not None else None,
        }


class RemoteConnector(Protocol):
    async def discover(self, token: str, organization: str | None, now: datetime) -> RemoteReport:
        """Read and normalize the provider's latest organization-level usage window."""
        ...
