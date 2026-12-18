"""The parts of a usage.recorded.v1 payload FinOps needs, parsed and validated."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

from agentos_finops.domain.money import parse_amount

SourceKind = Literal["native", "claude_code", "codex"]
USAGE_PRODUCERS = frozenset({"runtime", "ingestion"})

DecimalText = Annotated[str, StringConstraints(pattern=r"^-?[0-9]+(\.[0-9]{1,12})?$")]


class _Model(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)


class UsageSource(_Model):
    kind: SourceKind
    run_id: str | None = None
    session_id: str | None = None
    agent_id: UUID | None = None
    agent_version: Annotated[int, Field(ge=1)] | None = None
    simulated: bool = False


class UsageTokens(_Model):
    input_uncached: Annotated[int, Field(ge=0)]
    cache_read: Annotated[int, Field(ge=0)]
    cache_write: Annotated[int, Field(ge=0)]
    output: Annotated[int, Field(ge=0)]
    reasoning: Annotated[int, Field(ge=0)] | None = None


class UsagePricing(_Model):
    status: Literal["priced", "missing_rate", "unpriced"]
    currency: Literal["USD"]
    rate_version: str | None = None
    estimated_cost: DecimalText | None = None
    # Proposed additive field (contract request): cost reported by the provider itself.
    provider_reported_cost: DecimalText | None = None


class UsageRecordedV1(_Model):
    """contracts/events/usage.recorded/v1 `data`. Unknown additive fields are ignored."""

    usage_id: Annotated[str, StringConstraints(min_length=1, max_length=300)]
    source: UsageSource
    occurred_at: AwareDatetime
    provider: Annotated[str, StringConstraints(min_length=1, max_length=100)]
    model: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    tokens: UsageTokens
    pricing: UsagePricing


@dataclass(frozen=True, slots=True)
class UsageFact:
    """One tenant-scoped usage record as FinOps stores it. The key is (tenant_id, usage_id)."""

    tenant_id: UUID
    usage_id: str
    occurred_at: datetime
    source_kind: SourceKind
    producer: str
    provider: str
    model: str
    agent_id: UUID | None
    agent_version: int | None
    run_id: str | None
    session_id: str | None
    simulated: bool
    input_uncached: int
    cache_read: int
    cache_write: int
    output: int
    reasoning: int | None
    provider_reported_cost: Decimal | None
    producer_rate_version: str | None
    producer_estimated_cost: Decimal | None

    @classmethod
    def from_payload(cls, tenant_id: UUID, producer: str, payload: UsageRecordedV1) -> "UsageFact":
        reported = payload.pricing.provider_reported_cost
        estimated = payload.pricing.estimated_cost
        return cls(
            tenant_id=tenant_id,
            usage_id=payload.usage_id,
            occurred_at=payload.occurred_at,
            source_kind=payload.source.kind,
            producer=producer,
            provider=payload.provider,
            model=payload.model,
            agent_id=payload.source.agent_id,
            agent_version=payload.source.agent_version,
            run_id=payload.source.run_id,
            session_id=payload.source.session_id,
            simulated=payload.source.simulated,
            input_uncached=payload.tokens.input_uncached,
            cache_read=payload.tokens.cache_read,
            cache_write=payload.tokens.cache_write,
            output=payload.tokens.output,
            reasoning=payload.tokens.reasoning,
            provider_reported_cost=parse_amount(reported) if reported is not None else None,
            producer_rate_version=payload.pricing.rate_version,
            producer_estimated_cost=Decimal(estimated) if estimated is not None else None,
        )

    def billable_tokens(self) -> dict[str, int]:
        """Token categories that carry a price. Reasoning is a subset of output and never billed twice."""
        return {
            "input_uncached": self.input_uncached,
            "cache_read": self.cache_read,
            "cache_write": self.cache_write,
            "output": self.output,
        }
