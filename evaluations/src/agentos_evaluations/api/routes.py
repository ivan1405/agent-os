from typing import Annotated
from uuid import UUID

from agentos_auth import Auth, Principal
from agentos_service_kit import ApiError
from fastapi import APIRouter, Depends, Header, Query, Response

from agentos_evaluations.api.schemas import (
    CaseIn,
    CaseList,
    CaseOut,
    CheckInfo,
    CheckList,
    ComparisonOut,
    DatasetIn,
    DatasetOut,
    DatasetPage,
    DatasetUpdateIn,
    RunIn,
    RunOut,
    RunPage,
    RunSummaryOut,
)
from agentos_evaluations.application.errors import ValidationFailedError
from agentos_evaluations.application.service import (
    Actor,
    EvaluationsService,
    NewCase,
    NewDataset,
    NewRun,
)
from agentos_evaluations.domain.checks import CHECKS
from agentos_evaluations.domain.model import RunMode

Cursor = Annotated[str | None, Query(max_length=512)]
Limit = Annotated[int, Query(ge=1, le=100)]
Version = Annotated[int, Query(ge=1)]


def _tenant(principal: Principal) -> UUID:
    assert principal.tenant_id is not None
    return principal.tenant_id


def _actor(principal: Principal) -> Actor:
    return Actor(tenant_id=_tenant(principal), user_id=principal.user_id)


def public_router(auth: Auth, service: EvaluationsService) -> APIRouter:
    router = APIRouter(prefix="/api/v1/evaluations")
    read_datasets = Depends(auth.require("evaluations.dataset.read"))
    write_datasets = Depends(auth.require("evaluations.dataset.write"))
    read_runs = Depends(auth.require("evaluations.run.read"))
    create_runs = Depends(auth.require("evaluations.run.create"))
    live_role = auth.manifest.action("evaluations.run.live").min_role

    @router.get("/checks", tags=["datasets"])
    async def list_checks(_: Principal = read_datasets) -> CheckList:
        return CheckList(
            items=[
                CheckInfo(kind=c.kind, version=c.version, description=c.description)
                for c in CHECKS.values()
            ]
        )

    @router.get("/datasets", tags=["datasets"])
    async def list_datasets(
        agent_id: UUID | None = None,
        cursor: Cursor = None,
        limit: Limit = 50,
        principal: Principal = read_datasets,
    ) -> DatasetPage:
        page = await service.list_datasets(_tenant(principal), agent_id, cursor, limit)
        return DatasetPage(
            items=[DatasetOut.of(d) for d in page.items], next_cursor=page.next_cursor
        )

    @router.post("/datasets", status_code=201, tags=["datasets"])
    async def create_dataset(body: DatasetIn, principal: Principal = write_datasets) -> DatasetOut:
        dataset = await service.create_dataset(
            _actor(principal), NewDataset(body.agent_id, body.name, body.description)
        )
        return DatasetOut.of(dataset)

    @router.get("/datasets/{dataset_id}", tags=["datasets"])
    async def get_dataset(dataset_id: UUID, principal: Principal = read_datasets) -> DatasetOut:
        return DatasetOut.of(await service.get_dataset(_tenant(principal), dataset_id))

    @router.put("/datasets/{dataset_id}", tags=["datasets"])
    async def update_dataset(
        dataset_id: UUID, body: DatasetUpdateIn, principal: Principal = write_datasets
    ) -> DatasetOut:
        dataset = await service.update_dataset(
            _actor(principal), dataset_id, body.name, body.description
        )
        return DatasetOut.of(dataset)

    @router.get("/datasets/{dataset_id}/cases", tags=["datasets"])
    async def list_cases(
        dataset_id: UUID, include_archived: bool = False, principal: Principal = read_datasets
    ) -> CaseList:
        cases = await service.list_cases(_tenant(principal), dataset_id, include_archived)
        return CaseList(items=[CaseOut.of(c) for c in cases])

    @router.post("/datasets/{dataset_id}/cases", status_code=201, tags=["datasets"])
    async def add_case(
        dataset_id: UUID, body: CaseIn, principal: Principal = write_datasets
    ) -> CaseOut:
        case = await service.add_case(
            _actor(principal),
            dataset_id,
            NewCase(body.name, body.input, body.check.kind, body.check.version, body.check.spec),
        )
        return CaseOut.of(case)

    @router.delete("/datasets/{dataset_id}/cases/{case_id}", status_code=204, tags=["datasets"])
    async def archive_case(
        dataset_id: UUID, case_id: UUID, principal: Principal = write_datasets
    ) -> Response:
        await service.archive_case(_actor(principal), dataset_id, case_id)
        return Response(status_code=204)

    @router.get("/datasets/{dataset_id}/comparison", tags=["runs"])
    async def compare_versions(
        dataset_id: UUID,
        baseline_version: Version,
        candidate_version: Version,
        principal: Principal = read_runs,
    ) -> ComparisonOut:
        comparison = await service.compare_versions(
            _tenant(principal), dataset_id, baseline_version, candidate_version
        )
        return ComparisonOut.of(comparison)

    @router.get("/runs", tags=["runs"])
    async def list_runs(
        dataset_id: UUID | None = None,
        agent_id: UUID | None = None,
        agent_version: Annotated[int | None, Query(ge=1)] = None,
        cursor: Cursor = None,
        limit: Limit = 50,
        principal: Principal = read_runs,
    ) -> RunPage:
        filters = {"dataset_id": dataset_id, "agent_id": agent_id, "agent_version": agent_version}
        page = await service.list_runs(_tenant(principal), filters, cursor, limit)
        return RunPage(
            items=[RunSummaryOut.of(r) for r in page.items], next_cursor=page.next_cursor
        )

    @router.post("/runs", status_code=201, tags=["runs"])
    async def create_run(
        body: RunIn,
        idempotency_key: Annotated[
            str | None, Header(alias="Idempotency-Key", min_length=8, max_length=100)
        ] = None,
        principal: Principal = create_runs,
    ) -> RunOut:
        if body.mode is RunMode.LIVE and not principal.satisfies(live_role):
            raise ApiError(403, "forbidden", "Live evaluation needs an admin.")
        outputs = {item.case_id: item.output for item in body.outputs}
        if len(outputs) != len(body.outputs):
            raise ValidationFailedError("outputs", "duplicate case_id")
        run = await service.create_run(
            _actor(principal),
            NewRun(
                dataset_id=body.dataset_id,
                agent_version=body.agent_version,
                mode=body.mode,
                outputs=outputs,
                authorize_live_execution=body.authorize_live_execution,
            ),
            idempotency_key,
        )
        return RunOut.of(run)

    @router.get("/runs/{run_id}", tags=["runs"])
    async def get_run(run_id: UUID, principal: Principal = read_runs) -> RunOut:
        return RunOut.of(await service.get_run(_tenant(principal), run_id))

    return router
