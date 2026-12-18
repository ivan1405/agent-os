"""Effective-dated, immutable price table versions."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Row, func, select, text
from sqlalchemy.ext.asyncio import AsyncConnection

from agentos_finops.adapters.tables import price_versions
from agentos_finops.domain.pricing import TOKEN_CATEGORIES, PriceVersion

RATE_COLUMNS = {category: price_versions.c[f"rate_{category}"] for category in TOKEN_CATEGORIES}


@dataclass(frozen=True, slots=True)
class PriceVersionRecord:
    version: PriceVersion
    note: str | None
    created_by: UUID
    created_at: datetime


def version_from_row(row: Row[Any]) -> PriceVersion:
    data = row._mapping
    rates: dict[str, Decimal | None] = {
        category: data[f"rate_{category}"] for category in TOKEN_CATEGORIES
    }
    return PriceVersion(
        id=data["id"],
        revision=data["revision"],
        provider=data["provider"],
        model=data["model"],
        currency=data["currency"],
        effective_from=data["effective_from"],
        rates=rates,
    )


async def applicable_price(
    conn: AsyncConnection, tenant_id: UUID, provider: str, model: str, at: datetime
) -> PriceVersion | None:
    row = (
        await conn.execute(
            select(price_versions)
            .where(
                price_versions.c.tenant_id == tenant_id,
                price_versions.c.provider == provider,
                price_versions.c.model == model,
                price_versions.c.effective_from <= at,
            )
            .order_by(price_versions.c.effective_from.desc(), price_versions.c.revision.desc())
            .limit(1)
        )
    ).first()
    return version_from_row(row) if row is not None else None


async def load_versions(
    conn: AsyncConnection, tenant_id: UUID, provider: str | None = None, model: str | None = None
) -> list[PriceVersion]:
    query = select(price_versions).where(price_versions.c.tenant_id == tenant_id)
    if provider is not None:
        query = query.where(price_versions.c.provider == provider)
    if model is not None:
        query = query.where(price_versions.c.model == model)
    return [version_from_row(row) for row in await conn.execute(query)]


async def list_price_versions(
    conn: AsyncConnection, tenant_id: UUID, provider: str | None, model: str | None
) -> list[PriceVersionRecord]:
    query = select(price_versions).where(price_versions.c.tenant_id == tenant_id)
    if provider is not None:
        query = query.where(price_versions.c.provider == provider)
    if model is not None:
        query = query.where(price_versions.c.model == model)
    query = query.order_by(
        price_versions.c.provider,
        price_versions.c.model,
        price_versions.c.effective_from.desc(),
        price_versions.c.revision.desc(),
    ).limit(1000)
    return [
        PriceVersionRecord(
            version=version_from_row(row),
            note=row.note,
            created_by=row.created_by,
            created_at=row.created_at,
        )
        for row in await conn.execute(query)
    ]


async def create_price_version(
    conn: AsyncConnection,
    *,
    tenant_id: UUID,
    actor: UUID,
    provider: str,
    model: str,
    currency: str,
    effective_from: datetime,
    rates: Mapping[str, Decimal | None],
    note: str | None,
    now: datetime,
) -> PriceVersionRecord:
    """Versions are never edited. A correction for the same effective date gets the next revision."""
    await conn.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"finops:price:{tenant_id}:{provider}:{model}"},
    )
    current = (
        await conn.execute(
            select(func.max(price_versions.c.revision)).where(
                price_versions.c.tenant_id == tenant_id,
                price_versions.c.provider == provider,
                price_versions.c.model == model,
                price_versions.c.effective_from == effective_from,
            )
        )
    ).scalar_one_or_none()
    version_id = uuid4()
    revision = (current or 0) + 1
    await conn.execute(
        price_versions.insert().values(
            id=version_id,
            tenant_id=tenant_id,
            provider=provider,
            model=model,
            currency=currency,
            effective_from=effective_from,
            revision=revision,
            note=note,
            created_by=actor,
            created_at=now,
            **{f"rate_{category}": rates.get(category) for category in TOKEN_CATEGORIES},
        )
    )
    return PriceVersionRecord(
        version=PriceVersion(
            id=version_id,
            revision=revision,
            provider=provider,
            model=model,
            currency=currency,
            effective_from=effective_from,
            rates={category: rates.get(category) for category in TOKEN_CATEGORIES},
        ),
        note=note,
        created_by=actor,
        created_at=now,
    )
