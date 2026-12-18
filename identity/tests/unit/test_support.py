from pathlib import Path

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


def test_login_limiter_window() -> None:
    now = [1000.0]
    limiter = LoginLimiter(3, 60, clock=lambda: now[0])
    for _ in range(3):
        assert limiter.retry_after("ada@northwind.example") is None
        limiter.failed("ada@northwind.example")
    assert limiter.retry_after("ada@northwind.example") == 61
    assert limiter.retry_after("grace@northwind.example") is None
    now[0] += 61
    assert limiter.retry_after("ada@northwind.example") is None
    limiter.failed("ada@northwind.example")
    limiter.succeeded("ada@northwind.example")
    assert limiter.retry_after("ada@northwind.example") is None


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
