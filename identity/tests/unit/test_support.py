from pathlib import Path
from uuid import UUID

import pytest
from agentos_service_kit import ApiError
from sqlalchemy.engine import URL

from agentos_identity.adapters.cursors import Cursors
from agentos_identity.adapters.passwords import Passwords
from agentos_identity.adapters.ratelimit import LoginLimiter
from agentos_identity.config import Settings


def test_cursor_round_trip_and_scope_binding() -> None:
    cursors = Cursors(b"k" * 32)
    cursor = cursors.encode("members:tenant-a", ["ada@northwind.example", "id-1"])
    assert cursors.decode("members:tenant-a", cursor) == ["ada@northwind.example", "id-1"]
    with pytest.raises(ApiError) as other_tenant:
        cursors.decode("members:tenant-b", cursor)
    assert other_tenant.value.status == 400
    with pytest.raises(ApiError):
        cursors.decode("members:tenant-a", cursor[:-2] + "AA")
    with pytest.raises(ApiError):
        cursors.decode("members:tenant-a", "%%%")


def test_login_limiter_budgets_attempts_before_the_password_check() -> None:
    now = [1000.0]
    limiter = LoginLimiter(3, 60, clock=lambda: now[0])
    assert [limiter.acquire("ada@northwind.example") for _ in range(4)] == [None, None, None, 61]
    assert limiter.acquire("grace@northwind.example") is None
    now[0] += 61
    assert limiter.acquire("ada@northwind.example") is None
    limiter.succeeded("ada@northwind.example")
    assert [limiter.acquire("ada@northwind.example") for _ in range(3)] == [None, None, None]


def test_login_limiter_forgets_accounts_outside_the_window() -> None:
    now = [0.0]
    limiter = LoginLimiter(3, 60, clock=lambda: now[0])
    for index in range(1024):
        limiter.acquire(f"user{index}@unknown.example")
    assert len(limiter) == 1024
    now[0] += 61
    limiter.acquire("ada@northwind.example")
    assert len(limiter) == 1


async def test_passwords_hash_and_verify() -> None:
    passwords = Passwords()
    stored = passwords.hash("agentos-dev")
    assert stored.startswith("$argon2id$")
    assert await passwords.verify(stored, "agentos-dev") is True
    assert await passwords.verify(stored, "agentos-dev ") is False
    assert await passwords.verify(None, "agentos-dev") is False
    assert await passwords.verify("not-a-hash", "agentos-dev") is False


def test_settings_from_provisioned_secret_files(tmp_path: Path) -> None:
    (tmp_path / "db_password").write_text("s3cr3t/with:chars\n")
    settings = Settings.from_env({"AGENTOS_SECRETS_DIR": str(tmp_path)})
    assert settings.env == "production"
    assert settings.development is False
    assert settings.secure_cookies is True
    assert settings.database_url == URL.create(
        "postgresql+psycopg",
        username="identity",
        password="s3cr3t/with:chars",
        host="postgres",
        port=5432,
        database="identity",
    )
    assert "s3cr3t" not in repr(settings.database_url)


def test_settings_development_flag(tmp_path: Path) -> None:
    settings = Settings.from_env(
        {
            "AGENTOS_ENV": "development",
            "AGENTOS_DATABASE_URL": "postgresql+psycopg://u:p@db:5433/identity_test",
        }
    )
    assert (settings.development, settings.secure_cookies) == (True, False)
    assert (settings.database_url.host, settings.database_url.port) == ("db", 5433)


def test_settings_read_the_tenants_the_developer_signs_in_to() -> None:
    url = {"AGENTOS_DATABASE_URL": "postgresql+psycopg://u:p@db:5433/identity_test"}
    settings = Settings.from_env(
        {
            **url,
            "AGENTOS_DEV_USER_TENANTS": (
                " 0b7d1c3e-5a40-4c5e-9a43-1f0a7c2e9b01, 6f2e8a91-3c4b-4d7e-8f10-2a9b5c6d7e02 "
            ),
        }
    )
    assert settings.dev_user_tenants == (
        UUID("0b7d1c3e-5a40-4c5e-9a43-1f0a7c2e9b01"),
        UUID("6f2e8a91-3c4b-4d7e-8f10-2a9b5c6d7e02"),
    )
    assert Settings.from_env(url).dev_user_tenants == ()
