"""Evaluation domain values. Pure data, no I/O."""

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any
from uuid import UUID


class RunMode(StrEnum):
    SUPPLIED = "supplied"
    LIVE = "live"


class Outcome(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    ERROR = "error"


class CaseStatus(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    ERRORED = "errored"


@dataclass(frozen=True, slots=True)
class Issue:
    """What went wrong, by field path and code. Never contains output content."""

    field: str
    issue: str


@dataclass(frozen=True, slots=True)
class Dataset:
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


@dataclass(frozen=True, slots=True)
class Case:
    id: UUID
    tenant_id: UUID
    dataset_id: UUID
    name: str
    input: Any
    check_kind: str
    check_version: int
    check: dict[str, Any]
    archived: bool
    created_at: datetime


@dataclass(frozen=True, slots=True)
class CaseResult:
    case_id: UUID
    case_name: str
    status: CaseStatus
    check_kind: str
    check_version: int
    issues: tuple[Issue, ...]
    output_digest: str | None


@dataclass(frozen=True, slots=True)
class Summary:
    total: int
    passed: int
    failed: int
    errored: int
    pass_rate: Decimal
    outcome: Outcome


@dataclass(frozen=True, slots=True)
class Run:
    id: UUID
    tenant_id: UUID
    dataset_id: UUID
    dataset_revision: int
    agent_id: UUID
    agent_version: int
    agent_digest: str | None
    mode: RunMode
    summary: Summary
    created_by: UUID
    created_at: datetime
    completed_at: datetime
    results: tuple[CaseResult, ...] = field(default=())
