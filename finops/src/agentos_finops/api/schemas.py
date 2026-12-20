"""HTTP request and response bodies. Money and rates are decimal strings, never floats."""

from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_validator

AmountText = Annotated[str, Field(pattern=r"^-?[0-9]+(\.[0-9]+)?$", examples=["0.004"])]
LimitText = Annotated[str, Field(pattern=r"^[0-9]{1,12}(\.[0-9]{1,12})?$", examples=["250.00"])]
RateText = Annotated[str, Field(pattern=r"^[0-9]{1,9}(\.[0-9]{1,10})?$", examples=["2"])]
Currency = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]
Label = Annotated[str, StringConstraints(min_length=1, max_length=200, strip_whitespace=True)]
TeamName = Annotated[str, StringConstraints(min_length=1, max_length=80, strip_whitespace=True)]
SourceKind = Literal["native", "claude_code", "codex", "copilot"]
Basis = Literal["provider_reported", "estimated", "unpriced"]
Dimension = Literal["team", "person", "agent", "model", "provider", "source", "session", "date"]
SplitDimension = Literal["team", "person", "agent", "model", "provider", "source"]
Granularity = Literal["day", "week", "month"]
BudgetScope = Literal["tenant", "team", "agent", "model", "source"]
Threshold = Annotated[int, Field(ge=1, le=1000)]

ESTIMATE_NOTICE = (
    "Estimated costs come from this workspace's price tables and are not invoices. "
    "Provider-reported costs are shown separately; unpriced usage is counted, never guessed."
)


class _Out(BaseModel):
    model_config = ConfigDict(populate_by_name=True)


class ErrorDetail(BaseModel):
    field: str
    issue: str


class ErrorBody(BaseModel):
    code: str
    message: str
    correlation_id: str
    details: list[ErrorDetail] | None = None


class ErrorEnvelope(BaseModel):
    """contracts/http/common/v1/components.yaml#/components/schemas/Error"""

    error: ErrorBody


class Window(_Out):
    from_: datetime = Field(alias="from")
    until: datetime


class FreshnessOut(_Out):
    as_of: datetime
    partial: bool
    missing_sources: list[str]
    consumer_last_seen_at: datetime | None
    last_received_at: datetime | None
    skipped_days_pending: int


class CurrencyCost(_Out):
    currency: str
    estimated: AmountText
    provider_reported: AmountText
    total: AmountText = Field(description="estimated + provider_reported; excludes unpriced usage")


class TokenTotals(_Out):
    input_uncached: int
    cache_read: int
    cache_write: int
    output: int


class CostGroupOut(_Out):
    key: str
    records: int
    estimated_records: int
    provider_reported_records: int
    missing_rate_records: int
    missing_token_records: int
    costs: list[CurrencyCost]
    tokens: TokenTotals


class BreakdownItemOut(CostGroupOut):
    splits: list[CostGroupOut] | None = Field(
        default=None, description="Sub-groups by the requested `split` dimension, if any"
    )


class SummaryOut(_Out):
    window: Window
    totals: CostGroupOut
    freshness: FreshnessOut
    notice: str


class BreakdownOut(_Out):
    window: Window
    dimension: Dimension
    split: SplitDimension | None = None
    items: list[BreakdownItemOut]
    freshness: FreshnessOut
    notice: str


class SeriesPointOut(_Out):
    period: date = Field(description="UTC start of the day, ISO week (Monday) or month")
    records: int
    amount: AmountText = Field(description="Spend in the series currency; excludes unpriced")


class SeriesGroupOut(_Out):
    key: str
    records: int
    unmetered_records: int
    total: AmountText
    points: list[SeriesPointOut] = Field(description="One point per period, zero-filled")


class SeriesOut(_Out):
    window: Window
    granularity: Granularity
    dimension: SplitDimension | None
    currency: str | None = Field(
        description="Currency with the most priced records; null when nothing is priced"
    )
    periods: list[date]
    series: list[SeriesGroupOut] = Field(description="Top groups by spend, highest first")
    other: SeriesGroupOut | None = Field(description="Every group beyond `top`, folded")
    other_groups: int
    other_currency_records: int = Field(
        description="Priced in another currency: counted in records, not in amounts"
    )
    freshness: FreshnessOut
    notice: str


class TenantSpendList(_Out):
    window: Window
    items: list[CostGroupOut] = Field(description="One group per tenant; key is the tenant id")
    notice: str


class MemberTeamIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    team: TeamName


class MemberTeamOut(_Out):
    user_id: str
    team: str
    updated_by: UUID
    updated_at: datetime


class MemberTeamList(_Out):
    items: list[MemberTeamOut]


class LineTokens(_Out):
    """Null: the source did not report the category (usage.recorded.v1 1.1); never zero."""

    input_uncached: int | None
    cache_read: int | None
    cache_write: int | None
    output: int | None
    reasoning: int | None


class CostLineOut(_Out):
    usage_id: str
    occurred_at: datetime
    source_kind: str
    producer: str
    provider: str
    model: str
    agent_id: UUID | None
    agent_version: int | None
    run_id: str | None
    session_id: str | None
    simulated: bool
    tokens: LineTokens
    basis: Basis
    amount: AmountText | None
    currency: str | None
    rate_version: str | None = Field(description="Applied price table version label")
    price_version_id: UUID | None
    components: dict[str, AmountText]
    unpriced_reason: str | None = Field(
        description="missing_tokens:<categories>, no_price_version or no_rate:<category>"
    )
    missing_categories: list[str] = Field(
        description="Token categories the source did not report (null, not zero)"
    )
    provider_reported_cost: AmountText | None
    producer_rate_version: str | None
    producer_estimated_cost: AmountText | None
    ingested_via: Literal["live", "backfill"]
    received_at: datetime
    priced_at: datetime
    repricing_id: UUID | None


class CostLinePage(_Out):
    items: list[CostLineOut]
    next_cursor: str | None


class LineHistoryEntry(_Out):
    repricing_id: UUID
    repriced_at: datetime
    reason: str
    requested_by: UUID
    old_basis: Basis
    old_amount: AmountText | None
    old_currency: str | None
    old_rate_version: str | None
    new_basis: Basis
    new_amount: AmountText | None
    new_currency: str | None
    new_rate_version: str | None


class CostLineDetail(CostLineOut):
    history: list[LineHistoryEntry]


class RatesIn(BaseModel):
    """Price per one million tokens. Null or absent means the category has no price."""

    model_config = ConfigDict(extra="forbid")

    input_uncached: RateText | None = None
    cache_read: RateText | None = None
    cache_write: RateText | None = None
    output: RateText | None = None

    @model_validator(mode="after")
    def _one_rate(self) -> "RatesIn":
        if all(value is None for value in self.model_dump().values()):
            raise ValueError("at least one rate is required")
        return self


class PriceVersionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: Label
    model: Label
    currency: Currency = "USD"
    effective_from: AwareDatetime
    rates: RatesIn
    note: Annotated[str, StringConstraints(max_length=500)] | None = None


class PriceVersionOut(_Out):
    id: UUID
    provider: str
    model: str
    currency: str
    effective_from: datetime
    revision: int
    rate_version: str
    rates: dict[str, RateText | None]
    unit: Literal["per_million_tokens"] = "per_million_tokens"
    note: str | None
    created_by: UUID
    created_at: datetime


class PriceVersionList(_Out):
    items: list[PriceVersionOut]


class BudgetIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, StringConstraints(min_length=1, max_length=120, strip_whitespace=True)]
    scope: BudgetScope = "tenant"
    scope_value: Label | None = None
    currency: Currency = "USD"
    monthly_limit: LimitText
    thresholds: Annotated[list[Threshold], Field(min_length=1, max_length=10)] = [50, 80, 100]


class BudgetPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: (
        Annotated[str, StringConstraints(min_length=1, max_length=120, strip_whitespace=True)]
        | None
    ) = None
    monthly_limit: LimitText | None = None
    thresholds: Annotated[list[Threshold], Field(min_length=1, max_length=10)] | None = None
    status: Literal["active", "archived"] | None = None


class BudgetWarningOut(_Out):
    threshold: int
    spend: AmountText
    crossed_at: datetime


class BudgetStatusOut(_Out):
    month: str
    spend: AmountText
    remaining: AmountText
    utilization_percent: AmountText
    crossed_thresholds: list[int]
    missing_rate_records: int
    missing_token_records: int
    other_currency_records: int
    warnings: list[BudgetWarningOut]


class BudgetOut(_Out):
    id: UUID
    name: str
    scope: BudgetScope
    scope_value: str | None
    currency: str
    monthly_limit: AmountText
    thresholds: list[int]
    status: Literal["active", "archived"]
    enforcement: Literal["advisory"] = "advisory"
    created_by: UUID
    created_at: datetime
    updated_at: datetime
    current: BudgetStatusOut


class BudgetList(_Out):
    month: str
    items: list[BudgetOut]


class AllocationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    team: TeamName


class AllocationOut(_Out):
    agent_id: UUID
    team: str
    updated_by: UUID
    updated_at: datetime


class AllocationList(_Out):
    items: list[AllocationOut]


class RepricingIn(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    from_: AwareDatetime = Field(alias="from")
    until: AwareDatetime
    provider: Label | None = None
    model: Label | None = None
    reason: Annotated[str, StringConstraints(min_length=3, max_length=300, strip_whitespace=True)]


class RepricingOut(_Out):
    id: UUID
    requested_by: UUID
    reason: str
    from_: datetime = Field(alias="from")
    until: datetime
    provider: str | None
    model: str | None
    examined: int
    changed: int
    totals: dict[str, Any]
    created_at: datetime


class RepricingList(_Out):
    items: list[RepricingOut]


class RepricingChangeOut(_Out):
    usage_id: str
    old_basis: Basis
    old_amount: AmountText | None
    old_currency: str | None
    old_rate_version: str | None
    new_basis: Basis
    new_amount: AmountText | None
    new_currency: str | None
    new_rate_version: str | None


class RepricingChangePage(_Out):
    items: list[RepricingChangeOut]
    next_cursor: str | None


BackfillMode = Literal["incremental", "full"]


class BackfillIn(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    from_: AwareDatetime = Field(alias="from")
    until: AwareDatetime
    mode: BackfillMode = Field(
        default="incremental",
        description="incremental resumes after the last complete export of a window that "
        "contains this one (since_boundary); full re-reads the whole window",
    )


class BackfillSourceOut(_Out):
    source: str
    status: Literal[
        "pending", "completed", "incomplete", "unavailable", "not_licensed", "cancelled"
    ] = Field(
        description="not_licensed: the source answered 403 module_not_licensed for this tenant; "
        "it does not keep the backfill from completing"
    )
    pages: int
    records: int
    inserted: int
    duplicates: int
    rejected: int
    outside_window: int
    since_boundary: str | None = Field(
        default=None, description="Boundary of the previous export this incremental pull resumed"
    )
    boundary: str | None = Field(
        default=None, description="Snapshot boundary of this export (highest sequence included)"
    )
    snapshot_at: datetime | None = Field(description="When the source fixed the snapshot")
    coverage_complete: bool | None = None
    coverage_reasons: list[str] = Field(
        default_factory=list, description="Distinct reasons the source reported incomplete coverage"
    )
    available_from: datetime | None = Field(
        default=None, description="Deprecated, always null: coverage reports gaps instead"
    )
    error: str | None


class BackfillOut(_Out):
    id: UUID
    status: Literal["queued", "running", "completed", "partial", "failed", "cancelled"]
    from_: datetime = Field(alias="from")
    until: datetime
    mode: BackfillMode
    requested_by: UUID
    sources: list[BackfillSourceOut]
    inserted: int
    duplicates: int
    rejected: int
    error_code: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class BackfillList(_Out):
    items: list[BackfillOut]


class SkippedDayOut(_Out):
    day: str
    reason: str
    events: int
    first_occurred_at: datetime
    last_occurred_at: datetime
    last_skipped_at: datetime
    recovered_by: UUID | None
    recovered_at: datetime | None


class LicenseStateOut(_Out):
    status: str
    valid_from: datetime | None
    valid_until: datetime | None
    changed_at: datetime


class CoverageOut(_Out):
    last_license_event: LicenseStateOut | None
    skipped_days: list[SkippedDayOut]
    recent_backfills: list[BackfillOut]
    freshness: FreshnessOut
