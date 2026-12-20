"""The parts of a usage.recorded.v1 payload FinOps needs, parsed and validated.

Version 1.1: a token category is null when the source did not report it. Null is never zero:
FinOps keeps it null and does not estimate a cost for the line (see `domain/pricing.py`).
"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

from agentos_finops.domain.money import parse_amount

SourceKind = Literal["native", "claude_code", "codex", "copilot"]
TokenCategory = Literal["input_uncached", "cache_read", "cache_write", "output", "reasoning"]
USAGE_PRODUCERS = frozenset({"runtime", "ingestion"})
BILLABLE_CATEGORIES: tuple[str, ...] = ("input_uncached", "cache_read", "cache_write", "output")
CATEGORIES: tuple[str, ...] = (*BILLABLE_CATEGORIES, "reasoning")

DecimalText = Annotated[str, StringConstraints(pattern=r"^-?[0-9]+(\.[0-9]{1,12})?$")]
CurrencyCode = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]
Count = Annotated[int, Field(ge=0)]


class _Model(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)


class UsageSource(_Model):
    kind: SourceKind
    run_id: str | None = None
    session_id: str | None = None
    agent_id: UUID | None = None
    agent_version: Annotated[int, Field(ge=1)] | None = None
    simulated: bool = False
    imported_by: Annotated[str, Field(max_length=100)] | None = None
    initiated_by: Annotated[str, Field(max_length=100)] | None = None


class UsageTokens(_Model):
    input_uncached: Count | None
    cache_read: Count | None
    cache_write: Count | None
    output: Count | None
    reasoning: Count | None = None


class UsagePricing(_Model):
    status: Literal["priced", "missing_rate", "unpriced"]
    currency: Literal["USD"]
    rate_version: str | None = None
    estimated_cost: DecimalText | None = None


class ProviderReportedCost(_Model):
    amount: DecimalText
    currency: CurrencyCode


class UsageRecordedV1(_Model):
    """contracts/events/usage.recorded/v1 `data`. Unknown additive fields are ignored."""

    usage_id: Annotated[str, StringConstraints(min_length=1, max_length=300)]
    source: UsageSource
    occurred_at: AwareDatetime
    provider: Annotated[str, StringConstraints(min_length=1, max_length=100)]
    model: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    tokens: UsageTokens
    missing_categories: tuple[TokenCategory, ...] = ()
    provider_reported_cost: ProviderReportedCost | None = None
    pricing: UsagePricing

    def missing(self) -> tuple[str, ...]:
        """Categories the source did not report, in canonical order.

        A billable category is missing when it is null or declared missing. Reasoning is
        optional (a subset of output), so it is missing only when declared."""
        declared = set(self.missing_categories)
        return tuple(
            category
            for category in CATEGORIES
            if category in declared
            or (category != "reasoning" and getattr(self.tokens, category) is None)
        )


class UsageAttributedV1(_Model):
    """contracts/events/usage.attributed/v1 `data`: imported sessions that changed agent."""

    source: Literal["claude_code", "codex", "copilot"]
    session_ids: Annotated[
        tuple[Annotated[str, StringConstraints(min_length=1, max_length=300)], ...],
        Field(min_length=1, max_length=500),
    ]
    agent_id: UUID | None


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
    imported_by: str | None
    input_uncached: int | None
    cache_read: int | None
    cache_write: int | None
    output: int | None
    reasoning: int | None
    missing_categories: tuple[str, ...]
    provider_reported_cost: Decimal | None
    provider_reported_currency: str | None
    producer_rate_version: str | None
    producer_estimated_cost: Decimal | None
    initiated_by: str | None = None

    @classmethod
    def from_payload(cls, tenant_id: UUID, producer: str, payload: UsageRecordedV1) -> "UsageFact":
        reported = payload.provider_reported_cost
        estimated = payload.pricing.estimated_cost
        missing = payload.missing()
        tokens = payload.tokens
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
            imported_by=payload.source.imported_by,
            input_uncached=None if "input_uncached" in missing else tokens.input_uncached,
            cache_read=None if "cache_read" in missing else tokens.cache_read,
            cache_write=None if "cache_write" in missing else tokens.cache_write,
            output=None if "output" in missing else tokens.output,
            reasoning=None if "reasoning" in missing else tokens.reasoning,
            missing_categories=missing,
            provider_reported_cost=parse_amount(reported.amount) if reported else None,
            provider_reported_currency=reported.currency if reported else None,
            producer_rate_version=payload.pricing.rate_version,
            producer_estimated_cost=Decimal(estimated) if estimated is not None else None,
            initiated_by=payload.source.initiated_by,
        )

    def missing_billable(self) -> tuple[str, ...]:
        return tuple(c for c in BILLABLE_CATEGORIES if c in self.missing_categories)

    def billable_tokens(self) -> dict[str, int | None]:
        """Token categories that carry a price. Reasoning is a subset of output and never billed twice."""
        return {
            "input_uncached": self.input_uncached,
            "cache_read": self.cache_read,
            "cache_write": self.cache_write,
            "output": self.output,
        }
