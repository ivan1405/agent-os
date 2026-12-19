import json
from collections.abc import Iterator
from pathlib import Path
from uuid import UUID

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect
from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import create_async_engine

from agentos_identity.adapters.migrations import downgrade, upgrade
from agentos_identity.adapters.passwords import Passwords
from agentos_identity.adapters.seed import (
    Developer,
    SeedRefusedError,
    SeedResult,
    seed_dev_accounts,
)
from agentos_identity.adapters.store import IdentityStore
from agentos_identity.adapters.tables import metadata
from tests.conftest import DEV_ACCOUNTS
from tests.integration.conftest import ALEMBIC_INI, create_database, drop_database

pytestmark = pytest.mark.integration


@pytest.fixture
def empty_database(admin_url: URL) -> Iterator[URL]:
    url = create_database(admin_url)
    try:
        yield url
    finally:
        drop_database(admin_url, url)


def test_migrations_match_the_model_and_downgrade(empty_database: URL) -> None:
    upgrade(empty_database, ALEMBIC_INI)
    engine = create_engine(empty_database)
    try:
        with engine.connect() as conn:
            diff = compare_metadata(MigrationContext.configure(conn), metadata)
            assert diff == []
            assert sorted(inspect(conn).get_table_names()) == [
                "alembic_version",
                "approval_requirements",
                "memberships",
                "refresh_tokens",
                "sessions",
                "tenants",
                "users",
            ]
        downgrade(empty_database, ALEMBIC_INI)
        with engine.connect() as conn:
            assert inspect(conn).get_table_names() == ["alembic_version"]
    finally:
        engine.dispose()


async def test_seed_is_idempotent_and_development_only(empty_database: URL, tmp_path: Path) -> None:
    upgrade(empty_database, ALEMBIC_INI)
    engine = create_async_engine(empty_database)
    store = IdentityStore(engine)
    try:
        with pytest.raises(SeedRefusedError):
            await seed_dev_accounts(store, DEV_ACCOUNTS, Passwords(), env="production")
        seed = seed_dev_accounts
        first = await seed(store, DEV_ACCOUNTS, Passwords(), env="development", samples=True)
        second = await seed(store, DEV_ACCOUNTS, Passwords(), env="development", samples=True)
        assert (first.tenants, first.users_created, first.memberships_created) == (2, 7, 7)
        assert (second.users_created, second.memberships_created) == (0, 0)
        async with store.transaction() as tx:
            operator = await tx.user_by_email("operator@agentos.example")
            assert operator is not None and operator.platform_operator is True
            assert operator.password_hash.startswith("$argon2id$")
            assert await tx.memberships(operator.id) == []
    finally:
        await engine.dispose()
    assert json.loads(DEV_ACCOUNTS.read_text())["password"] == "agentos-dev"


async def test_seed_makes_the_developer_an_admin_of_only_the_tenant_their_sessions_go_to(
    empty_database: URL,
) -> None:
    upgrade(empty_database, ALEMBIC_INI)
    engine = create_async_engine(empty_database)
    store = IdentityStore(engine)
    northwind = UUID("0b7d1c3e-5a40-4c5e-9a43-1f0a7c2e9b01")
    try:
        # A stack seeded before AGENTOS_DEV_USER_TENANTS existed made the developer an admin of both.
        first = await seed_dev_accounts(
            store,
            DEV_ACCOUNTS,
            Passwords(),
            env="development",
            samples=True,
            developer=Developer(" Sam.Rivera@Example.com ", "Sam Rivera"),
        )
        again = await seed_dev_accounts(
            store,
            DEV_ACCOUNTS,
            Passwords(),
            env="development",
            samples=True,
            developer=Developer("sam.rivera@example.com", "Sam Rivera", (northwind,)),
        )
        assert (first.tenants, first.users_created, first.memberships_created) == (3, 8, 10)
        assert (again.users_created, again.memberships_created) == (0, 0)
        async with store.transaction() as tx:
            user = await tx.user_by_email("sam.rivera@example.com")
            assert user is not None
            assert (user.name, user.platform_operator) == ("Sam Rivera", False)
            assert await Passwords().verify(user.password_hash, "agentos-dev") is True
            assert [(m.tenant_slug, m.role) for m in await tx.memberships(user.id)] == [
                ("northwind", "admin")
            ]
            maya = await tx.user_by_email("maya@contoso.example")
            assert maya is not None
            assert [m.tenant_slug for m in await tx.memberships(maya.id)] == ["contoso"]
        with pytest.raises(ValueError):
            await seed_dev_accounts(
                store,
                DEV_ACCOUNTS,
                Passwords(),
                env="development",
                samples=True,
                developer=Developer("sam", ""),
            )
        with pytest.raises(ValueError):
            await seed_dev_accounts(
                store,
                DEV_ACCOUNTS,
                Passwords(),
                env="development",
                samples=True,
                developer=Developer("sam@example.com", "Sam", (UUID(int=1),)),
            )
    finally:
        await engine.dispose()


async def test_without_samples_only_the_developer_and_their_local_tenant_are_seeded(
    empty_database: URL,
) -> None:
    upgrade(empty_database, ALEMBIC_INI)
    engine = create_async_engine(empty_database)
    store = IdentityStore(engine)
    sam = Developer("sam@example.com", "Sam")
    try:
        nothing = await seed_dev_accounts(store, DEV_ACCOUNTS, Passwords(), env="development")
        assert nothing == SeedResult(tenants=0, users_created=0, memberships_created=0)
        # A stack seeded with samples earlier: the developer leaves the synthetic tenants.
        with_samples = await seed_dev_accounts(
            store, DEV_ACCOUNTS, Passwords(), env="development", samples=True, developer=sam
        )
        without = await seed_dev_accounts(
            store, DEV_ACCOUNTS, Passwords(), env="development", developer=sam
        )
        assert (with_samples.tenants, without.tenants, without.memberships_created) == (3, 1, 0)
        async with store.transaction() as tx:
            user = await tx.user_by_email("sam@example.com")
            assert user is not None
            assert [(m.tenant_slug, m.role) for m in await tx.memberships(user.id)] == [
                ("local", "admin")
            ]
        with pytest.raises(ValueError, match="AGENTOS_SAMPLE_DATA"):
            await seed_dev_accounts(
                store,
                DEV_ACCOUNTS,
                Passwords(),
                env="development",
                developer=Developer(
                    "sam@example.com", "Sam", (UUID("0b7d1c3e-5a40-4c5e-9a43-1f0a7c2e9b01"),)
                ),
            )
    finally:
        await engine.dispose()
