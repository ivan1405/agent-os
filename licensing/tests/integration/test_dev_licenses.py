"""Development default: `migrate` licenses every module for the development tenants."""

import asyncio
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
import pytest
from sqlalchemy.engine import URL

from agentos_licensing.cli import main
from tests.conftest import CATALOG, REPO_ROOT, TENANT_A, TENANT_B, Tokens, bearer
from tests.integration.conftest import ALEMBIC_INI

pytestmark = pytest.mark.integration
DEV_ACCOUNTS = REPO_ROOT / "contracts/auth/dev-accounts.json"
LOCAL = UUID("9e4c2a1f-7b3d-4f8e-a6c5-3d2b1e0f4a77")
EVERY_MODULE = [("evaluations", "active"), ("finops", "active"), ("governance", "active")]


async def migrate(
    monkeypatch: pytest.MonkeyPatch,
    database_url: URL,
    secrets_dir: Path,
    *,
    env: str,
    dev_licenses: str,
    sample_data: str = "on",
) -> None:
    for name, value in {
        "AGENTOS_ENV": env,
        "AGENTOS_DEV_LICENSES": dev_licenses,
        "AGENTOS_SAMPLE_DATA": sample_data,
        "AGENTOS_DATABASE_URL": database_url.render_as_string(hide_password=False),
        "AGENTOS_SECRETS_DIR": str(secrets_dir),
        "AGENTOS_CATALOG": str(CATALOG),
        "AGENTOS_DEV_ACCOUNTS": str(DEV_ACCOUNTS),
    }.items():
        monkeypatch.setenv(name, value)
    await asyncio.to_thread(main, ["migrate", "--config", str(ALEMBIC_INI)])


async def listed(client: httpx.AsyncClient, tokens: Tokens, path: str, tenant: object) -> Any:
    response = await client.get(
        path, params={"tenant_id": str(tenant)}, headers=bearer(tokens.operator())
    )
    assert response.status_code == 200, response.text
    return response.json()["items"]


async def grants(
    client: httpx.AsyncClient, tokens: Tokens, tenant: object
) -> list[tuple[str, str]]:
    items = await listed(client, tokens, "/api/v1/licensing/grants", tenant)
    return sorted((item["entitlement"], item["status"]) for item in items)


async def test_development_migrate_licenses_every_module_and_keeps_operator_changes(
    client: httpx.AsyncClient,
    tokens: Tokens,
    database_url: URL,
    secrets_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await migrate(monkeypatch, database_url, secrets_dir, env="development", dev_licenses="all")

    assert await grants(client, tokens, TENANT_A) == EVERY_MODULE
    assert await grants(client, tokens, TENANT_B) == EVERY_MODULE
    audit = await listed(client, tokens, "/api/v1/licensing/audit", TENANT_A)
    assert sorted((item["actor"], item["action"], item["entitlement"]) for item in audit) == [
        ("system:dev-licenses", "granted", "evaluations"),
        ("system:dev-licenses", "granted", "finops"),
        ("system:dev-licenses", "granted", "governance"),
    ]

    finops = next(
        item
        for item in await listed(client, tokens, "/api/v1/licensing/grants", TENANT_A)
        if item["entitlement"] == "finops"
    )
    revoked = await client.post(
        f"/api/v1/licensing/grants/{finops['id']}/revoke",
        json={},
        headers=bearer(tokens.operator()),
    )
    assert revoked.status_code == 200, revoked.text

    await migrate(monkeypatch, database_url, secrets_dir, env="development", dev_licenses="all")

    assert await grants(client, tokens, TENANT_A) == [
        ("evaluations", "active"),
        ("finops", "revoked"),
        ("governance", "active"),
    ]
    assert await grants(client, tokens, TENANT_B) == EVERY_MODULE


@pytest.mark.parametrize(("env", "dev_licenses"), [("production", "all"), ("development", "none")])
async def test_migrate_grants_nothing_outside_development_or_when_switched_off(
    client: httpx.AsyncClient,
    tokens: Tokens,
    database_url: URL,
    secrets_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    env: str,
    dev_licenses: str,
) -> None:
    await migrate(monkeypatch, database_url, secrets_dir, env=env, dev_licenses=dev_licenses)

    assert await grants(client, tokens, TENANT_A) == []
    assert await grants(client, tokens, TENANT_B) == []


async def test_without_sample_data_only_the_local_tenant_is_licensed(
    client: httpx.AsyncClient,
    tokens: Tokens,
    database_url: URL,
    secrets_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await migrate(
        monkeypatch,
        database_url,
        secrets_dir,
        env="development",
        dev_licenses="all",
        sample_data="off",
    )

    assert await grants(client, tokens, LOCAL) == EVERY_MODULE
    assert await grants(client, tokens, TENANT_A) == []
    assert await grants(client, tokens, TENANT_B) == []
