from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from agentos_evaluations.application.service import CaseChange, Comparison
from agentos_evaluations.domain.checks import Change
from agentos_evaluations.domain.model import (
    Case,
    CaseResult,
    CaseStatus,
    Dataset,
    Outcome,
    Run,
    RunMode,
)

Name = Annotated[str, StringConstraints(min_length=1, max_length=120)]
Text = Annotated[str, StringConstraints(max_length=2000)]
Rate = Annotated[str, StringConstraints(pattern=r"^(0|1)\.[0-9]{4}$")]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DatasetIn(Strict):
    agent_id: UUID
    name: Name
    description: Text | None = None


class DatasetUpdateIn(Strict):
    name: Name
    description: Text | None = None


class DatasetOut(Strict):
    id: UUID
    tenant_id: UUID
    agent_id: UUID
    name: str
    description: str | None
    revision: int
    case_count: int
    created_by: UUID
    created_at: datetime
    updated_at: datetime

    @classmethod
    def of(cls, dataset: Dataset) -> "DatasetOut":
        return cls.model_validate(dataset, from_attributes=True)


class DatasetPage(Strict):
    items: list[DatasetOut]
    next_cursor: str | None


class CheckIn(Strict):
    kind: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,39}$")]
    version: Annotated[int, Field(ge=1)]
    spec: dict[str, Any]


class CaseIn(Strict):
    name: Name
    input: Any
    check: CheckIn


class CaseOut(Strict):
    id: UUID
    dataset_id: UUID
    name: str
    input: Any
    check: CheckIn
    archived: bool
    created_at: datetime

    @classmethod
    def of(cls, case: Case) -> "CaseOut":
        return cls(
            id=case.id,
            dataset_id=case.dataset_id,
            name=case.name,
            input=case.input,
            check=CheckIn(kind=case.check_kind, version=case.check_version, spec=case.check),
            archived=case.archived,
            created_at=case.created_at,
        )


class CaseList(Strict):
    items: list[CaseOut]


class CheckInfo(Strict):
    kind: str
    version: int
    description: str


class CheckList(Strict):
    items: list[CheckInfo]


class SuppliedOutput(Strict):
    case_id: UUID
    output: Any


class RunIn(Strict):
    dataset_id: UUID
    agent_version: Annotated[int, Field(ge=1)]
    mode: RunMode = RunMode.SUPPLIED
    outputs: Annotated[list[SuppliedOutput], Field(max_length=500)] = []
    authorize_live_execution: bool = False


class IssueOut(Strict):
    field: str
    issue: str


class CaseResultOut(Strict):
    case_id: UUID
    case_name: str
    status: CaseStatus
    check_kind: str
    check_version: int
    issues: list[IssueOut]
    output_digest: str | None

    @classmethod
    def of(cls, result: CaseResult) -> "CaseResultOut":
        return cls(
            case_id=result.case_id,
            case_name=result.case_name,
            status=result.status,
            check_kind=result.check_kind,
            check_version=result.check_version,
            issues=[IssueOut(field=i.field, issue=i.issue) for i in result.issues],
            output_digest=result.output_digest,
        )


class RunSummaryOut(Strict):
    id: UUID
    tenant_id: UUID
    dataset_id: UUID
    dataset_revision: int
    agent_id: UUID
    agent_version: int
    agent_digest: str | None
    mode: RunMode
    outcome: Outcome
    total: int
    passed: int
    failed: int
    errored: int
    pass_rate: Rate
    created_by: UUID
    created_at: datetime
    completed_at: datetime

    @classmethod
    def fields_of(cls, run: Run) -> dict[str, Any]:
        s = run.summary
        return {
            "id": run.id,
            "tenant_id": run.tenant_id,
            "dataset_id": run.dataset_id,
            "dataset_revision": run.dataset_revision,
            "agent_id": run.agent_id,
            "agent_version": run.agent_version,
            "agent_digest": run.agent_digest,
            "mode": run.mode,
            "outcome": s.outcome,
            "total": s.total,
            "passed": s.passed,
            "failed": s.failed,
            "errored": s.errored,
            "pass_rate": str(s.pass_rate),
            "created_by": run.created_by,
            "created_at": run.created_at,
            "completed_at": run.completed_at,
        }

    @classmethod
    def of(cls, run: Run) -> "RunSummaryOut":
        return cls(**cls.fields_of(run))


class RunOut(RunSummaryOut):
    results: list[CaseResultOut]

    @classmethod
    def of(cls, run: Run) -> "RunOut":
        return cls(
            **RunSummaryOut.fields_of(run), results=[CaseResultOut.of(r) for r in run.results]
        )


class RunPage(Strict):
    items: list[RunSummaryOut]
    next_cursor: str | None


class CaseChangeOut(Strict):
    case_id: UUID
    case_name: str
    baseline: CaseStatus | None
    candidate: CaseStatus | None
    change: Change

    @classmethod
    def of(cls, change: CaseChange) -> "CaseChangeOut":
        return cls.model_validate(change, from_attributes=True)


class ComparisonOut(Strict):
    dataset_id: UUID
    baseline: RunSummaryOut
    candidate: RunSummaryOut
    pass_rate_delta: Annotated[str, StringConstraints(pattern=r"^-?[01]\.[0-9]{4}$")]
    regressed: int
    fixed: int
    cases: list[CaseChangeOut]

    @classmethod
    def of(cls, comparison: Comparison) -> "ComparisonOut":
        changes = [c.change for c in comparison.cases]
        return cls(
            dataset_id=comparison.dataset_id,
            baseline=RunSummaryOut.of(comparison.baseline),
            candidate=RunSummaryOut.of(comparison.candidate),
            pass_rate_delta=str(comparison.pass_rate_delta),
            regressed=changes.count(Change.REGRESSED),
            fixed=changes.count(Change.FIXED),
            cases=[CaseChangeOut.of(c) for c in comparison.cases],
        )
