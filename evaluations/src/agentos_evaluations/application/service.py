"""Evaluation use cases. Every operation is scoped to the caller's tenant."""

import hashlib
import json
import logging
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from agentos_messaging import EventEnvelope
from agentos_messaging.outbox import claim, enqueue
from agentos_service_kit import ApiError, current_correlation_id
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from agentos_evaluations.adapters import repository as repo
from agentos_evaluations.adapters.cursor import CursorCodec
from agentos_evaluations.adapters.tables import event_inbox, event_outbox
from agentos_evaluations.application.errors import (
    BadRequestError,
    ConflictError,
    DependencyUnavailableError,
    NotFoundError,
    PreconditionFailedError,
)
from agentos_evaluations.application.ports import (
    Clock,
    ExecutionFailedError,
    ExecutionLicense,
    LiveRunner,
    PortUnavailableError,
)
from agentos_evaluations.domain.checks import (
    MISSING,
    Change,
    compare,
    score_case,
    summarize,
    validate_check,
)
from agentos_evaluations.domain.model import (
    Case,
    CaseResult,
    CaseStatus,
    Dataset,
    Issue,
    Run,
    RunMode,
)

MODULE_ID = "evaluations"
_log = logging.getLogger("agentos.evaluations")


def utcnow() -> datetime:
    return datetime.now(UTC)


class InvalidRequestError(ApiError):
    def __init__(self, issues: list[Issue]) -> None:
        super().__init__(
            422,
            "validation_failed",
            "The request is invalid.",
            [{"field": i.field, "issue": i.issue} for i in issues],
        )


@dataclass(frozen=True, slots=True)
class Actor:
    tenant_id: UUID
    user_id: UUID


@dataclass(frozen=True, slots=True)
class Page[T]:
    items: list[T]
    next_cursor: str | None


@dataclass(frozen=True, slots=True)
class NewDataset:
    agent_id: UUID
    name: str
    description: str | None = None


@dataclass(frozen=True, slots=True)
class NewCase:
    name: str
    input: Any
    check_kind: str
    check_version: int
    check: dict[str, Any]


@dataclass(frozen=True, slots=True)
class NewRun:
    dataset_id: UUID
    agent_version: int
    mode: RunMode = RunMode.SUPPLIED
    outputs: dict[UUID, Any] = field(default_factory=dict)
    authorize_live_execution: bool = False


@dataclass(frozen=True, slots=True)
class CaseChange:
    case_id: UUID
    case_name: str
    baseline: CaseStatus | None
    candidate: CaseStatus | None
    change: Change


@dataclass(frozen=True, slots=True)
class Comparison:
    dataset_id: UUID
    baseline: Run
    candidate: Run
    pass_rate_delta: Decimal
    cases: list[CaseChange]


class _VersionPublished(BaseModel):
    model_config = ConfigDict(extra="ignore")
    agent_id: UUID
    version: int = Field(ge=1)
    digest: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")


def _digest(value: Any) -> str:
    canonical = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    return "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()


class EvaluationsService:
    def __init__(
        self,
        engine: AsyncEngine,
        cursors: CursorCodec,
        execution_license: ExecutionLicense,
        live_runner: LiveRunner | None = None,
        clock: Clock = utcnow,
    ) -> None:
        self._engine = engine
        self._cursors = cursors
        self._license = execution_license
        self._runner = live_runner
        self._clock = clock

    # Cursors -------------------------------------------------------------------

    def _after(self, cursor: str | None, tenant_id: UUID, listing: str) -> repo.Keyset | None:
        if cursor is None:
            return None
        values = self._cursors.decode(cursor, tenant_id, listing)
        try:
            return datetime.fromisoformat(values[0]), UUID(values[1])
        except (ValueError, IndexError) as exc:
            raise BadRequestError("The cursor is invalid.") from exc

    def _page[T](
        self, rows: list[T], limit: int, tenant_id: UUID, listing: str, key: Any
    ) -> Page[T]:
        if len(rows) <= limit:
            return Page(rows, None)
        items = rows[:limit]
        stamp, ident = key(items[-1])
        return Page(
            items, self._cursors.encode(tenant_id, listing, [stamp.isoformat(), str(ident)])
        )

    # Datasets and cases ------------------------------------------------------------

    async def list_datasets(
        self, tenant_id: UUID, agent_id: UUID | None, cursor: str | None, limit: int
    ) -> Page[Dataset]:
        after = self._after(cursor, tenant_id, "datasets")
        async with self._engine.connect() as conn:
            rows = await repo.list_datasets(conn, tenant_id, agent_id, after, limit)
        return self._page(rows, limit, tenant_id, "datasets", lambda d: (d.created_at, d.id))

    async def get_dataset(self, tenant_id: UUID, dataset_id: UUID) -> Dataset:
        async with self._engine.connect() as conn:
            dataset = await repo.get_dataset(conn, tenant_id, dataset_id)
        if dataset is None:
            raise NotFoundError("Dataset not found.")
        return dataset

    async def create_dataset(self, actor: Actor, data: NewDataset) -> Dataset:
        now = self._clock()
        dataset_id = uuid4()
        try:
            async with self._engine.begin() as conn:
                await repo.insert_dataset(
                    conn,
                    {
                        "id": dataset_id,
                        "tenant_id": actor.tenant_id,
                        "agent_id": data.agent_id,
                        "name": data.name,
                        "description": data.description,
                        "revision": 1,
                        "created_by": actor.user_id,
                        "created_at": now,
                        "updated_at": now,
                    },
                )
                created = await repo.get_dataset(conn, actor.tenant_id, dataset_id)
        except IntegrityError as exc:
            raise ConflictError("A dataset with this name already exists for the agent.") from exc
        assert created is not None
        return created

    async def update_dataset(
        self, actor: Actor, dataset_id: UUID, name: str, description: str | None
    ) -> Dataset:
        try:
            async with self._engine.begin() as conn:
                current = await repo.get_dataset(conn, actor.tenant_id, dataset_id, for_update=True)
                if current is None:
                    raise NotFoundError("Dataset not found.")
                await repo.update_dataset(
                    conn,
                    actor.tenant_id,
                    dataset_id,
                    {"name": name, "description": description, "updated_at": self._clock()},
                )
                updated = await repo.get_dataset(conn, actor.tenant_id, dataset_id)
        except IntegrityError as exc:
            raise ConflictError("A dataset with this name already exists for the agent.") from exc
        assert updated is not None
        return updated

    async def list_cases(
        self, tenant_id: UUID, dataset_id: UUID, include_archived: bool = False
    ) -> list[Case]:
        async with self._engine.connect() as conn:
            if await repo.get_dataset(conn, tenant_id, dataset_id) is None:
                raise NotFoundError("Dataset not found.")
            return await repo.list_cases(
                conn, tenant_id, dataset_id, include_archived=include_archived
            )

    async def add_case(self, actor: Actor, dataset_id: UUID, data: NewCase) -> Case:
        issues = validate_check(data.check_kind, data.check_version, data.check)
        if issues:
            raise InvalidRequestError(issues)
        case_id = uuid4()
        now = self._clock()
        try:
            async with self._engine.begin() as conn:
                if (
                    await repo.get_dataset(conn, actor.tenant_id, dataset_id, for_update=True)
                    is None
                ):
                    raise NotFoundError("Dataset not found.")
                await repo.insert_case(
                    conn,
                    {
                        "id": case_id,
                        "tenant_id": actor.tenant_id,
                        "dataset_id": dataset_id,
                        "name": data.name,
                        "input": data.input,
                        "check_kind": data.check_kind,
                        "check_version": data.check_version,
                        "check": data.check,
                        "archived": False,
                        "created_at": now,
                    },
                )
                await repo.bump_revision(conn, actor.tenant_id, dataset_id, now)
                case = await repo.get_case(conn, actor.tenant_id, dataset_id, case_id)
        except IntegrityError as exc:
            raise ConflictError("A case with this name already exists in the dataset.") from exc
        assert case is not None
        return case

    async def archive_case(self, actor: Actor, dataset_id: UUID, case_id: UUID) -> None:
        async with self._engine.begin() as conn:
            if await repo.get_dataset(conn, actor.tenant_id, dataset_id, for_update=True) is None:
                raise NotFoundError("Dataset not found.")
            case = await repo.get_case(conn, actor.tenant_id, dataset_id, case_id)
            if case is None:
                raise NotFoundError("Case not found.")
            if not case.archived:
                await repo.archive_case(conn, actor.tenant_id, case_id)
                await repo.bump_revision(conn, actor.tenant_id, dataset_id, self._clock())

    # Runs ------------------------------------------------------------------------

    @staticmethod
    def _request_hash(actor: Actor, data: NewRun) -> str:
        return _digest(
            {
                "by": str(actor.user_id),
                "dataset_id": str(data.dataset_id),
                "agent_version": data.agent_version,
                "mode": data.mode.value,
                "outputs": {str(k): v for k, v in data.outputs.items()},
                "live": data.authorize_live_execution,
            }
        ).removeprefix("sha256:")

    async def _replay(self, tenant_id: UUID, key: str, request_hash: str) -> Run | None:
        async with self._engine.connect() as conn:
            found = await repo.run_by_idempotency_key(conn, tenant_id, key)
            if found is None:
                return None
            run_id, stored = found
            if stored != request_hash:
                raise ConflictError("This Idempotency-Key was used with a different request.")
            return await repo.get_run(conn, tenant_id, run_id)

    async def create_run(
        self, actor: Actor, data: NewRun, idempotency_key: str | None = None
    ) -> Run:
        request_hash = self._request_hash(actor, data)
        if idempotency_key is not None:
            replay = await self._replay(actor.tenant_id, idempotency_key, request_hash)
            if replay is not None:
                return replay
        created_at = self._clock()
        async with self._engine.connect() as conn:
            dataset = await repo.get_dataset(conn, actor.tenant_id, data.dataset_id)
            if dataset is None:
                raise NotFoundError("Dataset not found.")
            active = await repo.list_cases(
                conn, actor.tenant_id, dataset.id, include_archived=False
            )
            digest = await repo.published_digest(
                conn, actor.tenant_id, dataset.agent_id, data.agent_version
            )
        if not active:
            raise InvalidRequestError([Issue("dataset_id", "has no active cases")])
        if data.mode is RunMode.SUPPLIED:
            known = {case.id for case in active}
            unknown = [str(case_id) for case_id in data.outputs if case_id not in known]
            if unknown:
                raise InvalidRequestError([Issue("outputs", "unknown or archived case")])
            outputs = {case.id: data.outputs.get(case.id, MISSING) for case in active}
        else:
            if data.outputs:
                raise InvalidRequestError([Issue("outputs", "must be empty for live runs")])
            await self._authorize_live(actor, data, digest)
            outputs = await self._execute(actor, dataset, data.agent_version, active)

        results: list[CaseResult] = []
        for case in active:
            output = outputs[case.id]
            status, issues = score_case(case.check_kind, case.check_version, case.check, output)
            results.append(
                CaseResult(
                    case_id=case.id,
                    case_name=case.name,
                    status=status,
                    check_kind=case.check_kind,
                    check_version=case.check_version,
                    issues=tuple(issues),
                    output_digest=None if output is MISSING else _digest(output),
                )
            )
        summary = summarize(result.status for result in results)
        run = Run(
            id=uuid4(),
            tenant_id=actor.tenant_id,
            dataset_id=dataset.id,
            dataset_revision=dataset.revision,
            agent_id=dataset.agent_id,
            agent_version=data.agent_version,
            agent_digest=digest,
            mode=data.mode,
            summary=summary,
            created_by=actor.user_id,
            created_at=created_at,
            completed_at=self._clock(),
            results=tuple(results),
        )
        try:
            async with self._engine.begin() as conn:
                await repo.insert_run(
                    conn,
                    {
                        "id": run.id,
                        "tenant_id": run.tenant_id,
                        "dataset_id": run.dataset_id,
                        "dataset_revision": run.dataset_revision,
                        "agent_id": run.agent_id,
                        "agent_version": run.agent_version,
                        "agent_digest": run.agent_digest,
                        "mode": run.mode.value,
                        "outcome": summary.outcome.value,
                        "total": summary.total,
                        "passed": summary.passed,
                        "failed": summary.failed,
                        "errored": summary.errored,
                        "pass_rate": summary.pass_rate,
                        "created_by": run.created_by,
                        "created_at": run.created_at,
                        "completed_at": run.completed_at,
                        "idempotency_key": idempotency_key,
                        "request_hash": request_hash,
                    },
                    [
                        {
                            "tenant_id": run.tenant_id,
                            "run_id": run.id,
                            "case_id": r.case_id,
                            "position": position,
                            "case_name": r.case_name,
                            "status": r.status.value,
                            "check_kind": r.check_kind,
                            "check_version": r.check_version,
                            "issues": [{"field": i.field, "issue": i.issue} for i in r.issues],
                            "output_digest": r.output_digest,
                        }
                        for position, r in enumerate(results)
                    ],
                )
                await enqueue(conn, event_outbox, self._completed_event(run))
        except IntegrityError as exc:
            if idempotency_key is not None:
                replay = await self._replay(actor.tenant_id, idempotency_key, request_hash)
                if replay is not None:
                    return replay
            raise ConflictError("The run could not be recorded.") from exc
        _log.info(
            "evaluation completed",
            extra={
                "fields": {
                    "run_id": str(run.id),
                    "mode": run.mode.value,
                    "outcome": summary.outcome.value,
                    "total": summary.total,
                    "passed": summary.passed,
                }
            },
        )
        return run

    async def _authorize_live(self, actor: Actor, data: NewRun, digest: str | None) -> None:
        if not data.authorize_live_execution:
            raise InvalidRequestError(
                [Issue("authorize_live_execution", "must be true to execute the agent")]
            )
        try:
            licensed = await self._license.active(actor.tenant_id)
        except PortUnavailableError as exc:
            raise DependencyUnavailableError("Licensing") from exc
        if not licensed:
            raise ApiError(
                403,
                "module_not_licensed",
                "Live evaluation needs an active runtime license; score supplied outputs instead.",
            )
        if digest is None:
            raise PreconditionFailedError(
                "Live evaluation runs only published versions.",
                "agent_version",
                "version_not_published",
            )
        if self._runner is None:
            raise DependencyUnavailableError("Runtime")

    async def _execute(
        self, actor: Actor, dataset: Dataset, version: int, active: list[Case]
    ) -> dict[UUID, Any]:
        assert self._runner is not None
        outputs: dict[UUID, Any] = {}
        for case in active:
            try:
                outputs[case.id] = await self._runner.execute(
                    actor.tenant_id, dataset.agent_id, version, case.input
                )
            except ExecutionFailedError:
                outputs[case.id] = MISSING
            except PortUnavailableError as exc:
                raise DependencyUnavailableError("Runtime") from exc
        return outputs

    @staticmethod
    def _completed_event(run: Run) -> EventEnvelope:
        summary = run.summary
        return EventEnvelope.new(
            "evaluation.completed.v1",
            producer=MODULE_ID,
            tenant_id=run.tenant_id,
            correlation_id=current_correlation_id(),
            event_id=run.id,
            occurred_at=run.completed_at,
            data={
                "evaluation_id": str(run.id),
                "agent_id": str(run.agent_id),
                "agent_version": run.agent_version,
                "suite_id": str(run.dataset_id),
                "outcome": summary.outcome.value,
                "passed": summary.passed,
                "failed": summary.failed,
                "errored": summary.errored,
                "pass_rate": str(summary.pass_rate),
                "mode": run.mode.value,
            },
        )

    async def get_run(self, tenant_id: UUID, run_id: UUID) -> Run:
        async with self._engine.connect() as conn:
            run = await repo.get_run(conn, tenant_id, run_id)
        if run is None:
            raise NotFoundError("Evaluation run not found.")
        return run

    async def list_runs(
        self, tenant_id: UUID, filters: Mapping[str, Any], cursor: str | None, limit: int
    ) -> Page[Run]:
        after = self._after(cursor, tenant_id, "runs")
        async with self._engine.connect() as conn:
            rows = await repo.list_runs(conn, tenant_id, filters, after, limit)
        return self._page(rows, limit, tenant_id, "runs", lambda r: (r.created_at, r.id))

    async def compare_versions(
        self, tenant_id: UUID, dataset_id: UUID, baseline_version: int, candidate_version: int
    ) -> Comparison:
        async with self._engine.connect() as conn:
            if await repo.get_dataset(conn, tenant_id, dataset_id) is None:
                raise NotFoundError("Dataset not found.")
            baseline = await repo.latest_run(conn, tenant_id, dataset_id, baseline_version)
            candidate = await repo.latest_run(conn, tenant_id, dataset_id, candidate_version)
        for version, run in ((baseline_version, baseline), (candidate_version, candidate)):
            if run is None:
                raise PreconditionFailedError(
                    f"Version {version} has no evaluation run on this dataset.",
                    "agent_version",
                    "not_evaluated",
                )
        assert baseline is not None and candidate is not None
        before = {r.case_id: r.status for r in baseline.results}
        after = {r.case_id: r.status for r in candidate.results}
        names = {r.case_id: r.case_name for r in (*baseline.results, *candidate.results)}
        changes = compare(before, after)
        return Comparison(
            dataset_id=dataset_id,
            baseline=baseline,
            candidate=candidate,
            pass_rate_delta=candidate.summary.pass_rate - baseline.summary.pass_rate,
            cases=[
                CaseChange(case_id, names[case_id], before.get(case_id), after.get(case_id), change)
                for case_id, change in changes.items()
            ],
        )

    # Event consumers ---------------------------------------------------------------

    async def on_version_published(self, envelope: EventEnvelope) -> None:
        try:
            data = _VersionPublished.model_validate(envelope.data)
        except ValidationError:
            _log.warning("ignoring invalid event", extra={"fields": {"event_id": str(envelope.id)}})
            return
        async with self._engine.begin() as conn:
            if not await claim(
                conn, event_inbox, envelope, "evaluations__agent_version_published_v1"
            ):
                return
            await repo.record_published_version(
                conn,
                {
                    "tenant_id": envelope.tenant_id,
                    "agent_id": data.agent_id,
                    "version": data.version,
                    "digest": data.digest,
                    "published_at": envelope.occurred_at,
                },
            )
