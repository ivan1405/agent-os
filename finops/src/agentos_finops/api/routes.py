"""Public FinOps API. Every route is role-gated and licensed per tenant (module.yaml actions)."""

from collections.abc import Awaitable, Callable
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from agentos_auth import Principal
from agentos_service_kit import ApiError
from fastapi import APIRouter, Depends, Path, Query, Request, Response
from pydantic import AwareDatetime
from sqlalchemy import Row, select
from sqlalchemy.exc import IntegrityError

from agentos_finops.adapters.cursor import InvalidCursorError
from agentos_finops.adapters.tables import license_states
from agentos_finops.api.container import Container
from agentos_finops.api.schemas import (
    ESTIMATE_NOTICE,
    AllocationIn,
    AllocationList,
    AllocationOut,
    BackfillIn,
    BackfillList,
    BackfillOut,
    Basis,
    BreakdownItemOut,
    BreakdownOut,
    BudgetIn,
    BudgetList,
    BudgetOut,
    BudgetPatch,
    BudgetStatusOut,
    BudgetWarningOut,
    CostGroupOut,
    CostLineDetail,
    CostLineOut,
    CostLinePage,
    CoverageOut,
    CurrencyCost,
    Dimension,
    ErrorEnvelope,
    FreshnessOut,
    Granularity,
    LicenseStateOut,
    LineHistoryEntry,
    LineTokens,
    MemberTeamIn,
    MemberTeamList,
    MemberTeamOut,
    PriceVersionIn,
    PriceVersionList,
    PriceVersionOut,
    RepricingChangeOut,
    RepricingChangePage,
    RepricingIn,
    RepricingList,
    RepricingOut,
    SeriesGroupOut,
    SeriesOut,
    SeriesPointOut,
    SkippedDayOut,
    SourceKind,
    SplitDimension,
    SummaryOut,
    TenantSpendList,
    TokenTotals,
    Window,
)
from agentos_finops.application import allocations, backfill, budgets, costs, prices, repricing
from agentos_finops.application.attribution import UNASSIGNED_TEAM
from agentos_finops.domain.budgets import month_bounds, month_of
from agentos_finops.domain.money import format_decimal, parse_amount, parse_rate
from agentos_finops.domain.pricing import TOKEN_CATEGORIES

_ERRORS: dict[int | str, dict[str, Any]] = {
    status: {"model": ErrorEnvelope, "description": description}
    for status, description in {
        401: "Not signed in or the session expired.",
        403: "Forbidden (role) or module_not_licensed for this workspace.",
        404: "Not found in this workspace.",
        422: "Invalid request.",
        503: "A required dependency (for example licensing) is unavailable.",
    }.items()
}

router = APIRouter(prefix="/api/v1/finops", tags=["finops"], responses=_ERRORS)

MONTH_PATTERN = r"^[0-9]{4}-(0[1-9]|1[0-2])$"


def get_container(request: Request) -> Container:
    container: Container = request.app.state.container
    return container


def requires(action: str) -> Callable[[Request], Awaitable[Principal]]:
    async def dependency(request: Request) -> Principal:
        return await get_container(request).auth.require(action)(request)

    return dependency


def tenant_of(principal: Principal) -> UUID:
    if principal.tenant_id is None:
        raise ApiError(403, "forbidden", "Select a workspace first.")
    return principal.tenant_id


def _invalid(field: str, issue: str) -> ApiError:
    return ApiError(
        422, "validation_failed", "The request is invalid.", [{"field": field, "issue": issue}]
    )


def resolve_window(
    from_at: datetime | None, until_at: datetime | None, now: datetime, max_days: int
) -> tuple[datetime, datetime]:
    """Both bounds or neither; the default is the current UTC calendar month. [from, until)."""
    if from_at is None and until_at is None:
        return month_bounds(month_of(now))
    if from_at is None or until_at is None:
        raise _invalid("from", "from and until must be given together")
    if from_at >= until_at:
        raise _invalid("until", "until must be after from")
    if until_at - from_at > timedelta(days=max_days):
        raise _invalid("until", f"the window may span at most {max_days} days")
    return from_at, until_at


ContainerDep = Annotated[Container, Depends(get_container)]
CostReader = Annotated[Principal, Depends(requires("finops.cost.read"))]
PEOPLE_ACTION = "finops.people.read"
PERSON_ID = r"^[A-Za-z0-9_.:@-]{1,100}$"


async def require_people(request: Request, dimensions: tuple[str | None, ...]) -> None:
    """Per-person spend is for tenant admins only (`finops.people.read`)."""
    if "person" in dimensions:
        await requires(PEOPLE_ACTION)(request)


async def cost_filters(
    request: Request,
    principal: CostReader,
    container: ContainerDep,
    from_: Annotated[AwareDatetime | None, Query(alias="from")] = None,
    until: AwareDatetime | None = None,
    agent_id: UUID | None = None,
    team: Annotated[str | None, Query(max_length=80)] = None,
    provider: Annotated[str | None, Query(max_length=100)] = None,
    model: Annotated[str | None, Query(max_length=200)] = None,
    source: SourceKind | None = None,
    assistants_only: Annotated[
        bool, Query(description="Only usage from Claude Code, Codex and Copilot CLI.")
    ] = False,
    basis: Basis | None = None,
    simulated: bool | None = None,
    person: Annotated[
        str | None,
        Query(
            max_length=100,
            description="Only usage of this person (imported for them or started by them); "
            "`unattributed` for usage with no known person. Needs finops.people.read.",
        ),
    ] = None,
    imported_by: Annotated[
        Literal["me"] | None,
        Query(
            description="`me`: only usage imported from the caller's own machine folders and "
            "sources. Native runs have no importer and are excluded."
        ),
    ] = None,
) -> costs.CostFilters:
    start, end = resolve_window(from_, until, container.clock(), container.max_window_days)
    if person is not None:
        await require_people(request, ("person",))
    return costs.CostFilters(
        from_at=start,
        until_at=end,
        agent_id=agent_id,
        team=team,
        provider=provider,
        model=model,
        source=source,
        assistants_only=assistants_only,
        basis=basis,
        simulated=simulated,
        imported_by=principal.subject if imported_by == "me" else None,
        person=person,
    )


Filters = Annotated[costs.CostFilters, Depends(cost_filters)]


def _amount(value: Decimal | None) -> str | None:
    return None if value is None else format_decimal(value)


def _group_out(group: costs.CostGroup) -> CostGroupOut:
    return CostGroupOut(
        key=group.key,
        records=group.records,
        estimated_records=group.estimated_records,
        provider_reported_records=group.provider_reported_records,
        missing_rate_records=group.missing_rate_records,
        missing_token_records=group.missing_token_records,
        costs=[
            CurrencyCost(
                currency=currency,
                estimated=format_decimal(amounts.estimated),
                provider_reported=format_decimal(amounts.provider_reported),
                total=format_decimal(amounts.total),
            )
            for currency, amounts in sorted(group.costs.items())
        ],
        tokens=TokenTotals(**group.tokens),
    )


def _freshness_out(fresh: costs.Freshness) -> FreshnessOut:
    return FreshnessOut(
        as_of=fresh.as_of,
        partial=fresh.partial,
        missing_sources=fresh.missing_sources,
        consumer_last_seen_at=fresh.consumer_last_seen_at,
        last_received_at=fresh.last_received_at,
        skipped_days_pending=fresh.skipped_days_pending,
    )


def _line_out(row: Row[Any]) -> dict[str, Any]:
    return {
        "usage_id": row.usage_id,
        "occurred_at": row.occurred_at,
        "source_kind": row.source_kind,
        "producer": row.producer,
        "provider": row.provider,
        "model": row.model,
        "agent_id": row.agent_id,
        "agent_version": row.agent_version,
        "run_id": row.run_id,
        "session_id": row.session_id,
        "simulated": row.simulated,
        "tokens": LineTokens(
            input_uncached=row.input_uncached,
            cache_read=row.cache_read,
            cache_write=row.cache_write,
            output=row.output,
            reasoning=row.reasoning,
        ),
        "basis": row.basis,
        "amount": _amount(row.amount),
        "currency": row.currency,
        "rate_version": row.rate_version,
        "price_version_id": row.price_version_id,
        "components": dict(row.components),
        "unpriced_reason": row.unpriced_reason,
        "missing_categories": list(row.missing_categories),
        "provider_reported_cost": _amount(row.provider_reported_cost),
        "producer_rate_version": row.producer_rate_version,
        "producer_estimated_cost": _amount(row.producer_estimated_cost),
        "ingested_via": row.ingested_via,
        "received_at": row.received_at,
        "priced_at": row.priced_at,
        "repricing_id": row.repricing_id,
    }


@router.get("/summary", response_model=SummaryOut)
async def get_summary(
    principal: CostReader, filters: Filters, container: ContainerDep
) -> SummaryOut:
    tenant_id = tenant_of(principal)
    async with container.engine.connect() as conn:
        totals = await costs.summarize(conn, tenant_id, filters)
        fresh = await costs.freshness(
            conn, tenant_id, filters.from_at, filters.until_at, container.clock()
        )
    return SummaryOut(
        window=Window.model_validate({"from": filters.from_at, "until": filters.until_at}),
        totals=_group_out(totals),
        freshness=_freshness_out(fresh),
        notice=ESTIMATE_NOTICE,
    )


def _item_out(group: costs.CostGroup) -> BreakdownItemOut:
    splits = None
    if group.splits is not None:
        splits = [_group_out(sub) for _, sub in sorted(group.splits.items())]
    return BreakdownItemOut(**_group_out(group).model_dump(), splits=splits)


@router.get("/breakdown", response_model=BreakdownOut)
async def get_breakdown(
    request: Request,
    principal: CostReader,
    filters: Filters,
    container: ContainerDep,
    dimension: Dimension,
    split: Annotated[
        SplitDimension | None,
        Query(description="Second dimension: each item carries its sub-groups in `splits`."),
    ] = None,
) -> BreakdownOut:
    """Per-person groups (`dimension` or `split` = `person`) need finops.people.read."""
    await require_people(request, (dimension, split))
    if split is not None and split == dimension:
        raise _invalid("split", "split must differ from dimension")
    tenant_id = tenant_of(principal)
    async with container.engine.connect() as conn:
        groups = await costs.aggregate(conn, tenant_id, filters, dimension, split)
        fresh = await costs.freshness(
            conn, tenant_id, filters.from_at, filters.until_at, container.clock()
        )
    return BreakdownOut(
        window=Window.model_validate({"from": filters.from_at, "until": filters.until_at}),
        dimension=dimension,
        split=split,
        items=[_item_out(group) for group in groups],
        freshness=_freshness_out(fresh),
        notice=ESTIMATE_NOTICE,
    )


def _series_group_out(group: costs.SeriesGroup, periods: list[date]) -> SeriesGroupOut:
    zero = (0, Decimal(0))
    return SeriesGroupOut(
        key=group.key,
        records=group.records,
        unmetered_records=group.unmetered_records,
        total=format_decimal(group.total),
        points=[
            SeriesPointOut(
                period=period,
                records=group.points.get(period, zero)[0],
                amount=format_decimal(group.points.get(period, zero)[1]),
            )
            for period in periods
        ],
    )


@router.get("/series", response_model=SeriesOut)
async def get_series(
    request: Request,
    principal: CostReader,
    filters: Filters,
    container: ContainerDep,
    granularity: Granularity = "day",
    dimension: Annotated[
        SplitDimension | None,
        Query(description="One series per group of this dimension; omit for the total."),
    ] = None,
    top: Annotated[int, Query(ge=1, le=20)] = 6,
) -> SeriesOut:
    """Spend over time in UTC periods. Per-person series need finops.people.read."""
    await require_people(request, (dimension,))
    tenant_id = tenant_of(principal)
    async with container.engine.connect() as conn:
        result = await costs.series(conn, tenant_id, filters, granularity, dimension, top)
        fresh = await costs.freshness(
            conn, tenant_id, filters.from_at, filters.until_at, container.clock()
        )
    return SeriesOut(
        window=Window.model_validate({"from": filters.from_at, "until": filters.until_at}),
        granularity=granularity,
        dimension=dimension,
        currency=result.currency,
        periods=result.periods,
        series=[_series_group_out(group, result.periods) for group in result.groups],
        other=_series_group_out(result.other, result.periods) if result.other else None,
        other_groups=result.other_groups,
        other_currency_records=result.other_currency_records,
        freshness=_freshness_out(fresh),
        notice=ESTIMATE_NOTICE,
    )


@router.get("/platform/tenants", response_model=TenantSpendList)
async def list_tenant_spend(
    principal: Annotated[Principal, Depends(requires("finops.platform.read"))],
    container: ContainerDep,
    from_: Annotated[AwareDatetime | None, Query(alias="from")] = None,
    until: AwareDatetime | None = None,
) -> TenantSpendList:
    """Platform operators: spend per tenant (organization) across the deployment."""
    start, end = resolve_window(from_, until, container.clock(), container.max_window_days)
    async with container.engine.connect() as conn:
        groups = await costs.aggregate_tenants(conn, start, end)
    return TenantSpendList(
        window=Window.model_validate({"from": start, "until": end}),
        items=[_group_out(group) for group in groups],
        notice=ESTIMATE_NOTICE,
    )


@router.get("/cost-lines", response_model=CostLinePage)
async def list_cost_lines(
    principal: CostReader,
    filters: Filters,
    container: ContainerDep,
    cursor: Annotated[str | None, Query(max_length=600)] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> CostLinePage:
    """Drill-down from any aggregate: pass the same filters to list the supporting lines."""
    tenant_id = tenant_of(principal)
    scope = f"cost-lines:{filters.fingerprint()}"
    after: tuple[datetime, str] | None = None
    if cursor:
        try:
            position = container.cursors.decode(cursor, tenant_id, scope)
            after = (datetime.fromisoformat(position["o"]), str(position["u"]))
        except (InvalidCursorError, KeyError, ValueError) as exc:
            raise ApiError(400, "bad_request", "The cursor is invalid for this query.") from exc
    async with container.engine.connect() as conn:
        rows = await costs.list_lines(conn, tenant_id, filters, after, limit + 1)
    next_cursor = None
    if len(rows) > limit:
        rows = rows[:limit]
        last = rows[-1]
        next_cursor = container.cursors.encode(
            tenant_id, scope, {"o": last.occurred_at.isoformat(), "u": last.usage_id}
        )
    return CostLinePage(
        items=[CostLineOut(**_line_out(row)) for row in rows], next_cursor=next_cursor
    )


@router.get("/cost-lines/{usage_id}", response_model=CostLineDetail)
async def get_cost_line(
    principal: CostReader, container: ContainerDep, usage_id: str
) -> CostLineDetail:
    tenant_id = tenant_of(principal)
    async with container.engine.connect() as conn:
        found = await costs.get_line(conn, tenant_id, usage_id)
    if found is None:
        raise ApiError(404, "not_found", "Cost line not found.")
    line, history = found
    return CostLineDetail(
        **_line_out(line),
        history=[
            LineHistoryEntry(
                repricing_id=entry.repricing_id,
                repriced_at=entry.created_at,
                reason=entry.reason,
                requested_by=entry.requested_by,
                old_basis=entry.old_basis,
                old_amount=_amount(entry.old_amount),
                old_currency=entry.old_currency,
                old_rate_version=entry.old_rate_version,
                new_basis=entry.new_basis,
                new_amount=_amount(entry.new_amount),
                new_currency=entry.new_currency,
                new_rate_version=entry.new_rate_version,
            )
            for entry in history
        ],
    )


def _price_out(record: prices.PriceVersionRecord) -> PriceVersionOut:
    version = record.version
    return PriceVersionOut(
        id=version.id,
        provider=version.provider,
        model=version.model,
        currency=version.currency,
        effective_from=version.effective_from,
        revision=version.revision,
        rate_version=version.label,
        rates={category: _amount(version.rates.get(category)) for category in TOKEN_CATEGORIES},
        note=record.note,
        created_by=record.created_by,
        created_at=record.created_at,
    )


@router.get("/price-versions", response_model=PriceVersionList)
async def list_price_versions(
    principal: Annotated[Principal, Depends(requires("finops.price.read"))],
    container: ContainerDep,
    provider: Annotated[str | None, Query(max_length=100)] = None,
    model: Annotated[str | None, Query(max_length=200)] = None,
) -> PriceVersionList:
    async with container.engine.connect() as conn:
        records = await prices.list_price_versions(conn, tenant_of(principal), provider, model)
    return PriceVersionList(items=[_price_out(record) for record in records])


@router.post("/price-versions", response_model=PriceVersionOut, status_code=201)
async def create_price_version(
    principal: Annotated[Principal, Depends(requires("finops.price.write"))],
    container: ContainerDep,
    body: PriceVersionIn,
) -> PriceVersionOut:
    """Adds an immutable version. Existing cost lines keep their applied version until an
    explicit repricing; new usage is priced with the version effective at its time."""
    rates = {
        category: parse_rate(value) if value is not None else None
        for category, value in body.rates.model_dump().items()
    }
    async with container.engine.begin() as conn:
        record = await prices.create_price_version(
            conn,
            tenant_id=tenant_of(principal),
            actor=principal.user_id,
            provider=body.provider,
            model=body.model,
            currency=body.currency,
            effective_from=body.effective_from,
            rates=rates,
            note=body.note,
            now=container.clock(),
        )
    return _price_out(record)


def _validate_scope(scope: str, value: str | None) -> str | None:
    if scope == "tenant":
        if value is not None:
            raise _invalid("scope_value", "a tenant budget takes no scope value")
        return None
    if value is None:
        raise _invalid("scope_value", f"a {scope} budget needs a scope value")
    if scope == "agent":
        try:
            return str(UUID(value))
        except ValueError as exc:
            raise _invalid("scope_value", "an agent budget needs an agent id") from exc
    if scope == "source" and value not in ("native", "claude_code", "codex", "copilot"):
        raise _invalid("scope_value", "source must be native, claude_code, codex or copilot")
    return value


def _budget_out(row: Row[Any], status: budgets.BudgetStatus) -> BudgetOut:
    return BudgetOut(
        id=row.id,
        name=row.name,
        scope=row.scope,
        scope_value=row.scope_value,
        currency=row.currency,
        monthly_limit=format_decimal(row.monthly_limit),
        thresholds=list(row.thresholds),
        status=row.status,
        created_by=row.created_by,
        created_at=row.created_at,
        updated_at=row.updated_at,
        current=BudgetStatusOut(
            month=status.month,
            spend=format_decimal(status.spend),
            remaining=format_decimal(status.remaining),
            utilization_percent=format_decimal(status.utilization_percent),
            crossed_thresholds=status.crossed_thresholds,
            missing_rate_records=status.missing_rate_records,
            missing_token_records=status.missing_token_records,
            other_currency_records=status.other_currency_records,
            warnings=[
                BudgetWarningOut(
                    threshold=warning.threshold,
                    spend=format_decimal(warning.spend),
                    crossed_at=warning.crossed_at,
                )
                for warning in status.warnings
            ],
        ),
    )


MonthQuery = Annotated[str | None, Query(pattern=MONTH_PATTERN, description="YYYY-MM (UTC)")]
BudgetReader = Annotated[Principal, Depends(requires("finops.budget.read"))]
BudgetWriter = Annotated[Principal, Depends(requires("finops.budget.write"))]


@router.get("/budgets", response_model=BudgetList)
async def list_budgets(
    principal: BudgetReader,
    container: ContainerDep,
    month: MonthQuery = None,
    include_archived: bool = False,
) -> BudgetList:
    tenant_id = tenant_of(principal)
    now = container.clock()
    selected = month or month_of(now)
    async with container.engine.begin() as conn:
        rows = await budgets.list_budgets(conn, tenant_id, include_archived)
        items = [
            _budget_out(row, await budgets.budget_status(conn, row, selected, now)) for row in rows
        ]
    return BudgetList(month=selected, items=items)


@router.post("/budgets", response_model=BudgetOut, status_code=201)
async def create_budget(
    principal: BudgetWriter, container: ContainerDep, body: BudgetIn
) -> BudgetOut:
    tenant_id = tenant_of(principal)
    scope_value = _validate_scope(body.scope, body.scope_value)
    limit = parse_amount(body.monthly_limit)
    if limit <= 0:
        raise _invalid("monthly_limit", "the monthly limit must be greater than zero")
    now = container.clock()
    async with container.engine.begin() as conn:
        row = await budgets.create_budget(
            conn,
            tenant_id=tenant_id,
            actor=principal.user_id,
            name=body.name,
            scope=body.scope,
            scope_value=scope_value,
            currency=body.currency,
            monthly_limit=limit,
            thresholds=body.thresholds,
            now=now,
        )
        if row is None:
            raise ApiError(409, "conflict", "A budget with this name already exists.")
        status = await budgets.budget_status(conn, row, month_of(now), now)
    return _budget_out(row, status)


@router.get("/budgets/{budget_id}", response_model=BudgetOut)
async def get_budget(
    principal: BudgetReader, container: ContainerDep, budget_id: UUID, month: MonthQuery = None
) -> BudgetOut:
    now = container.clock()
    async with container.engine.begin() as conn:
        row = await budgets.get_budget(conn, tenant_of(principal), budget_id)
        if row is None:
            raise ApiError(404, "not_found", "Budget not found.")
        status = await budgets.budget_status(conn, row, month or month_of(now), now)
    return _budget_out(row, status)


@router.patch("/budgets/{budget_id}", response_model=BudgetOut)
async def update_budget(
    principal: BudgetWriter, container: ContainerDep, budget_id: UUID, body: BudgetPatch
) -> BudgetOut:
    changes: dict[str, Any] = body.model_dump(exclude_none=True)
    if "monthly_limit" in changes:
        changes["monthly_limit"] = parse_amount(changes["monthly_limit"])
        if changes["monthly_limit"] <= 0:
            raise _invalid("monthly_limit", "the monthly limit must be greater than zero")
    if not changes:
        raise _invalid("body", "nothing to change")
    now = container.clock()
    try:
        async with container.engine.begin() as conn:
            row = await budgets.update_budget(conn, tenant_of(principal), budget_id, changes, now)
            if row is None:
                raise ApiError(404, "not_found", "Budget not found.")
            status = await budgets.budget_status(conn, row, month_of(now), now)
    except IntegrityError as exc:
        raise ApiError(409, "conflict", "A budget with this name already exists.") from exc
    return _budget_out(row, status)


def _allocation_out(row: Row[Any]) -> AllocationOut:
    return AllocationOut(
        agent_id=row.agent_id, team=row.team, updated_by=row.updated_by, updated_at=row.updated_at
    )


AllocationWriter = Annotated[Principal, Depends(requires("finops.allocation.write"))]


@router.get("/allocations", response_model=AllocationList)
async def list_allocations(principal: CostReader, container: ContainerDep) -> AllocationList:
    async with container.engine.connect() as conn:
        rows = await allocations.list_allocations(conn, tenant_of(principal))
    return AllocationList(items=[_allocation_out(row) for row in rows])


@router.put("/allocations/{agent_id}", response_model=AllocationOut)
async def assign_team(
    principal: AllocationWriter, container: ContainerDep, agent_id: UUID, body: AllocationIn
) -> AllocationOut:
    if body.team == UNASSIGNED_TEAM:
        raise _invalid("team", f"'{UNASSIGNED_TEAM}' is reserved")
    async with container.engine.begin() as conn:
        row = await allocations.assign_team(
            conn, tenant_of(principal), agent_id, body.team, principal.user_id, container.clock()
        )
    return _allocation_out(row)


@router.delete("/allocations/{agent_id}", status_code=204)
async def remove_allocation(
    principal: AllocationWriter, container: ContainerDep, agent_id: UUID
) -> Response:
    async with container.engine.begin() as conn:
        removed = await allocations.remove_assignment(conn, tenant_of(principal), agent_id)
    if not removed:
        raise ApiError(404, "not_found", "Allocation not found.")
    return Response(status_code=204)


def _member_team_out(row: Row[Any]) -> MemberTeamOut:
    return MemberTeamOut(
        user_id=row.user_id, team=row.team, updated_by=row.updated_by, updated_at=row.updated_at
    )


PeopleReader = Annotated[Principal, Depends(requires(PEOPLE_ACTION))]
PersonId = Annotated[str, Path(pattern=PERSON_ID)]


@router.get("/member-teams", response_model=MemberTeamList)
async def list_member_teams(principal: PeopleReader, container: ContainerDep) -> MemberTeamList:
    """People-to-team assignments, used for usage without an agent allocation."""
    async with container.engine.connect() as conn:
        rows = await allocations.list_member_teams(conn, tenant_of(principal))
    return MemberTeamList(items=[_member_team_out(row) for row in rows])


@router.put("/member-teams/{user_id}", response_model=MemberTeamOut)
async def assign_member_team(
    principal: AllocationWriter, container: ContainerDep, user_id: PersonId, body: MemberTeamIn
) -> MemberTeamOut:
    if body.team == UNASSIGNED_TEAM:
        raise _invalid("team", f"'{UNASSIGNED_TEAM}' is reserved")
    async with container.engine.begin() as conn:
        row = await allocations.assign_member_team(
            conn, tenant_of(principal), user_id, body.team, principal.user_id, container.clock()
        )
    return _member_team_out(row)


@router.delete("/member-teams/{user_id}", status_code=204)
async def remove_member_team(
    principal: AllocationWriter, container: ContainerDep, user_id: PersonId
) -> Response:
    async with container.engine.begin() as conn:
        removed = await allocations.remove_member_team(conn, tenant_of(principal), user_id)
    if not removed:
        raise ApiError(404, "not_found", "Team assignment not found.")
    return Response(status_code=204)


def _repricing_out(row: Row[Any]) -> RepricingOut:
    return RepricingOut.model_validate(
        {
            "id": row.id,
            "requested_by": row.requested_by,
            "reason": row.reason,
            "from": row.from_at,
            "until": row.until_at,
            "provider": row.provider,
            "model": row.model,
            "examined": row.examined,
            "changed": row.changed,
            "totals": row.totals,
            "created_at": row.created_at,
        }
    )


@router.post("/repricings", response_model=RepricingOut, status_code=201)
async def run_repricing(
    principal: Annotated[Principal, Depends(requires("finops.reprice.run"))],
    container: ContainerDep,
    body: RepricingIn,
) -> RepricingOut:
    """Synchronously reprices estimated and unpriced lines in the window and records an audit."""
    start, end = resolve_window(
        body.from_, body.until, container.clock(), container.max_window_days
    )
    async with container.engine.begin() as conn:
        row = await repricing.reprice(
            conn,
            tenant_id=tenant_of(principal),
            actor=principal.user_id,
            scope=repricing.RepricingScope(
                from_at=start, until_at=end, provider=body.provider, model=body.model
            ),
            reason=body.reason,
            now=container.clock(),
        )
    return _repricing_out(row)


@router.get("/repricings", response_model=RepricingList)
async def list_repricings(
    principal: CostReader,
    container: ContainerDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> RepricingList:
    async with container.engine.connect() as conn:
        rows = await repricing.list_repricings(conn, tenant_of(principal), limit)
    return RepricingList(items=[_repricing_out(row) for row in rows])


@router.get("/repricings/{repricing_id}", response_model=RepricingOut)
async def get_repricing(
    principal: CostReader, container: ContainerDep, repricing_id: UUID
) -> RepricingOut:
    async with container.engine.connect() as conn:
        row = await repricing.get_repricing(conn, tenant_of(principal), repricing_id)
    if row is None:
        raise ApiError(404, "not_found", "Repricing not found.")
    return _repricing_out(row)


@router.get("/repricings/{repricing_id}/changes", response_model=RepricingChangePage)
async def list_repricing_changes(
    principal: CostReader,
    container: ContainerDep,
    repricing_id: UUID,
    cursor: Annotated[str | None, Query(max_length=600)] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> RepricingChangePage:
    tenant_id = tenant_of(principal)
    scope = f"repricing-changes:{repricing_id}"
    after: str | None = None
    if cursor:
        try:
            after = str(container.cursors.decode(cursor, tenant_id, scope)["u"])
        except (InvalidCursorError, KeyError) as exc:
            raise ApiError(400, "bad_request", "The cursor is invalid for this query.") from exc
    async with container.engine.connect() as conn:
        if await repricing.get_repricing(conn, tenant_id, repricing_id) is None:
            raise ApiError(404, "not_found", "Repricing not found.")
        rows = await repricing.list_changes(conn, tenant_id, repricing_id, after, limit + 1)
    next_cursor = None
    if len(rows) > limit:
        rows = rows[:limit]
        next_cursor = container.cursors.encode(tenant_id, scope, {"u": rows[-1].usage_id})
    return RepricingChangePage(
        items=[
            RepricingChangeOut(
                usage_id=row.usage_id,
                old_basis=row.old_basis,
                old_amount=_amount(row.old_amount),
                old_currency=row.old_currency,
                old_rate_version=row.old_rate_version,
                new_basis=row.new_basis,
                new_amount=_amount(row.new_amount),
                new_currency=row.new_currency,
                new_rate_version=row.new_rate_version,
            )
            for row in rows
        ],
        next_cursor=next_cursor,
    )


def _backfill_out(row: Row[Any]) -> BackfillOut:
    return BackfillOut.model_validate(
        {
            "id": row.id,
            "status": row.status,
            "from": row.from_at,
            "until": row.until_at,
            "mode": row.mode,
            "requested_by": row.requested_by,
            "sources": row.sources,
            "inserted": row.inserted,
            "duplicates": row.duplicates,
            "rejected": row.rejected,
            "error_code": row.error_code,
            "created_at": row.created_at,
            "started_at": row.started_at,
            "finished_at": row.finished_at,
        }
    )


@router.post("/backfills", response_model=BackfillOut, status_code=202)
async def request_backfill(
    principal: Annotated[Principal, Depends(requires("finops.backfill.run"))],
    container: ContainerDep,
    body: BackfillIn,
) -> BackfillOut:
    """Queues a backfill of eligible usage history from the source services' exports.
    The worker re-checks the license before and during the run."""
    now = container.clock()
    start, end = resolve_window(body.from_, body.until, now, container.max_window_days)
    if end > now + timedelta(minutes=5):
        raise _invalid("until", "a backfill cannot reach into the future")
    try:
        async with container.engine.begin() as conn:
            row = await backfill.request_backfill(
                conn,
                tenant_id=tenant_of(principal),
                actor=principal.user_id,
                from_at=start,
                until_at=end,
                mode=body.mode,
                now=now,
            )
    except backfill.BackfillConflictError as exc:
        raise ApiError(409, "conflict", "A backfill is already queued or running.") from exc
    return _backfill_out(row)


@router.get("/backfills", response_model=BackfillList)
async def list_backfills(
    principal: CostReader,
    container: ContainerDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> BackfillList:
    async with container.engine.connect() as conn:
        rows = await backfill.list_backfills(conn, tenant_of(principal), limit)
    return BackfillList(items=[_backfill_out(row) for row in rows])


@router.get("/backfills/{backfill_id}", response_model=BackfillOut)
async def get_backfill(
    principal: CostReader, container: ContainerDep, backfill_id: UUID
) -> BackfillOut:
    async with container.engine.connect() as conn:
        row = await backfill.get_backfill(conn, tenant_of(principal), backfill_id)
    if row is None:
        raise ApiError(404, "not_found", "Backfill not found.")
    return _backfill_out(row)


@router.get("/coverage", response_model=CoverageOut)
async def get_coverage(
    principal: CostReader,
    container: ContainerDep,
    from_: Annotated[AwareDatetime | None, Query(alias="from")] = None,
    until: AwareDatetime | None = None,
) -> CoverageOut:
    """Skipped periods (usage that arrived while unlicensed), recent backfills and freshness."""
    tenant_id = tenant_of(principal)
    now = container.clock()
    start, end = resolve_window(from_, until, now, container.max_window_days)
    async with container.engine.connect() as conn:
        license_row = (
            await conn.execute(
                select(license_states).where(license_states.c.tenant_id == tenant_id)
            )
        ).first()
        days = await costs.skipped_days(conn, tenant_id, 400)
        recent = await backfill.list_backfills(conn, tenant_id, 5)
        fresh = await costs.freshness(conn, tenant_id, start, end, now)
    return CoverageOut(
        last_license_event=(
            LicenseStateOut(
                status=license_row.status,
                valid_from=license_row.valid_from,
                valid_until=license_row.valid_until,
                changed_at=license_row.changed_at,
            )
            if license_row is not None
            else None
        ),
        skipped_days=[
            SkippedDayOut(
                day=day.day.isoformat(),
                reason=day.reason,
                events=day.events,
                first_occurred_at=day.first_occurred_at,
                last_occurred_at=day.last_occurred_at,
                last_skipped_at=day.last_skipped_at,
                recovered_by=day.recovered_by,
                recovered_at=day.recovered_at,
            )
            for day in days
        ],
        recent_backfills=[_backfill_out(row) for row in recent],
        freshness=_freshness_out(fresh),
    )
