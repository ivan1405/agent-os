"""HTTP request and response bodies. Ratios are decimal strings; every rate has its denominator."""

from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

RatioText = Annotated[str, Field(pattern=r"^[01](\.[0-9]{1,4})?$", examples=["0.6667"])]
SourceKind = Literal["native", "claude_code", "codex", "copilot"]
RunStatus = Literal["succeeded", "failed", "cancelled", "timed_out"]
Dimension = Literal["agent", "source", "provider", "model", "status"]
Interval = Literal["hour", "day"]
TelemetryState = Literal["active", "idle", "no_telemetry"]
BucketState = Literal["observed", "partial", "no_telemetry"]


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
    consumer_last_seen_at: datetime | None = Field(
        description="Oldest heartbeat of this module's consumers; null if one never ran."
    )
    last_received_at: datetime | None = Field(
        description="When the newest projected event for this workspace was received."
    )
    partial: bool = Field(description="Events in the window were skipped and not recovered.")
    skipped_days_pending: int


class RunMetricsOut(_Out):
    runs: int
    succeeded: int
    failed: int
    cancelled: int
    timed_out: int
    success_rate: RatioText | None = Field(
        description="succeeded / success_rate_denominator; null when the denominator is 0."
    )
    success_rate_denominator: int = Field(description="succeeded + failed + timed_out")
    p95_latency_ms: int | None = Field(description="Nearest-rank p95 of run durations.")
    latency_samples: int


class TokenTotals(_Out):
    input_uncached: int
    cache_read: int
    cache_write: int
    output: int
    reasoning: int


class UsageTotalsOut(_Out):
    records: int
    simulated_records: int
    incomplete_records: int = Field(
        description="Records missing at least one token category (null, not zero); token "
        "totals sum reported counts only."
    )
    tokens: TokenTotals


class SessionTotalsOut(_Out):
    sessions: int
    messages: int


class SourceTelemetryOut(_Out):
    source: SourceKind
    state: TelemetryState = Field(
        description="no_telemetry: nothing ever received; idle: telemetry exists, zero activity."
    )
    first_event_at: datetime | None
    last_event_at: datetime | None
    last_received_at: datetime | None
    records_in_window: int


class OverviewOut(_Out):
    window: Window
    runs: RunMetricsOut
    usage: UsageTotalsOut
    sessions: SessionTotalsOut
    sources: list[SourceTelemetryOut]
    freshness: FreshnessOut


class TrendBucketOut(_Out):
    start: datetime
    end: datetime
    state: BucketState
    runs: RunMetricsOut
    usage: UsageTotalsOut
    sessions: SessionTotalsOut
    drilldown: dict[str, str] = Field(description="Query for GET /usage-records in this bucket.")


class TrendsOut(_Out):
    window: Window
    interval: Interval
    time_zone: Literal["UTC"] = "UTC"
    buckets: list[TrendBucketOut]
    freshness: FreshnessOut


class BreakdownItemOut(_Out):
    key: str
    usage: UsageTotalsOut | None
    runs: RunMetricsOut | None
    drilldown: dict[str, str] | None = Field(
        description="Query for GET /usage-records behind this row; null if not filterable."
    )


class BreakdownOut(_Out):
    window: Window
    dimension: Dimension
    items: list[BreakdownItemOut]
    freshness: FreshnessOut


class RunOut(_Out):
    run_id: str
    agent_id: UUID
    agent_version: int
    status: RunStatus
    mode: str
    started_at: datetime
    finished_at: datetime
    duration_ms: int
    tool_call_count: int | None
    error_code: str | None
    usage_records_declared: int


class RunPage(_Out):
    items: list[RunOut]
    next_cursor: str | None


class RunDetail(RunOut):
    usage: UsageTotalsOut
    usage_ids: list[str]
    missing_usage_ids: list[str] = Field(
        description="Usage ids the run reported that this module has not received."
    )
    telemetry: Literal["complete", "incomplete"] = Field(
        description="incomplete while reported usage is missing or a linked usage record lacks "
        "token categories."
    )


class SessionOut(_Out):
    session_id: str
    source: SourceKind
    revision: int
    project_label: str | None
    started_at: datetime
    ended_at: datetime | None
    duration_ms: int | None
    message_count: int
    usage_record_count: int
    models: list[str]


class SessionPage(_Out):
    items: list[SessionOut]
    next_cursor: str | None


class SessionDetail(SessionOut):
    usage: UsageTotalsOut
    telemetry: Literal["complete", "incomplete"] = Field(
        description="incomplete while fewer usage records arrived than the import reported or "
        "a linked usage record lacks token categories."
    )


class RecordTokens(_Out):
    """Null: the source did not report the category (usage.recorded.v1 1.1); never zero."""

    input_uncached: int | None
    cache_read: int | None
    cache_write: int | None
    output: int | None
    reasoning: int | None


class UsageRecordOut(_Out):
    usage_id: str
    occurred_at: datetime
    source: SourceKind
    producer: str
    provider: str
    model: str
    agent_id: UUID | None
    agent_version: int | None
    run_id: str | None
    session_id: str | None
    simulated: bool
    tokens: RecordTokens
    missing_categories: list[str]
    telemetry: Literal["complete", "incomplete"] = Field(
        description="incomplete when a billable token category was not reported."
    )
    pricing_status: str
    ingested_via: Literal["live", "backfill"]


class UsagePage(_Out):
    items: list[UsageRecordOut]
    next_cursor: str | None


class SkippedDayOut(_Out):
    stream: Literal["sessions", "runs", "usage"]
    day: date
    reason: str
    events: int
    recovered_at: datetime | None
    recovered_by: UUID | None


BackfillMode = Literal["incremental", "full"]


class BackfillIn(_Out):
    from_: AwareDatetime = Field(alias="from")
    until: AwareDatetime
    mode: BackfillMode = Field(
        default="incremental",
        description="incremental resumes after the last complete export of a window that "
        "contains this one (since_boundary); full re-reads the whole window",
    )


class BackfillOut(_Out):
    id: UUID
    status: str
    window: Window
    mode: BackfillMode
    requested_by: UUID
    inserted: int
    duplicates: int
    rejected: int
    error_code: str | None
    sources: list[dict[str, Any]]
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class BackfillList(_Out):
    items: list[BackfillOut]


class CoverageOut(_Out):
    window: Window
    sources: list[SourceTelemetryOut]
    skipped: list[SkippedDayOut]
    backfills: list[BackfillOut]
    freshness: FreshnessOut
