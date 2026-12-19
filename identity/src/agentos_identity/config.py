import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from agentos_service_kit import read_secret
from sqlalchemy.engine import URL


@dataclass(frozen=True)
class Settings:
    env: str
    secrets_dir: Path
    database_url: URL
    manifest_path: Path
    dev_accounts_path: Path
    log_level: str = "INFO"
    dev_user_email: str = ""
    dev_user_name: str = ""
    dev_user_tenants: tuple[UUID, ...] = ()
    sample_data: bool = False
    access_ttl_seconds: int = 15 * 60
    session_ttl_seconds: int = 8 * 60 * 60
    service_token_ttl_seconds: int = 5 * 60
    login_attempts: int = 5
    login_window_seconds: int = 15 * 60

    @property
    def development(self) -> bool:
        return self.env == "development"

    @property
    def secure_cookies(self) -> bool:
        return not self.development

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> "Settings":
        env = os.environ if environ is None else environ
        secrets_dir = Path(env.get("AGENTOS_SECRETS_DIR", "/run/agentos"))
        sample_data = env.get("AGENTOS_SAMPLE_DATA") or "off"
        if sample_data not in ("on", "off"):
            raise ValueError("AGENTOS_SAMPLE_DATA must be on or off")
        return cls(
            env=env.get("AGENTOS_ENV", "production"),
            secrets_dir=secrets_dir,
            database_url=database_url(env, secrets_dir),
            manifest_path=Path(env.get("AGENTOS_MANIFEST", "/app/module.yaml")),
            dev_accounts_path=Path(env.get("AGENTOS_DEV_ACCOUNTS", "/app/dev-accounts.json")),
            log_level=env.get("AGENTOS_LOG_LEVEL", "INFO"),
            dev_user_email=env.get("AGENTOS_DEV_USER_EMAIL", ""),
            dev_user_name=env.get("AGENTOS_DEV_USER_NAME", ""),
            dev_user_tenants=tuple(
                UUID(value.strip())
                for value in env.get("AGENTOS_DEV_USER_TENANTS", "").split(",")
                if value.strip()
            ),
            sample_data=sample_data == "on",
        )


def database_url(env: Mapping[str, str], secrets_dir: Path) -> URL:
    """AGENTOS_DATABASE_URL wins (tests); otherwise the provisioned role and its password file."""
    explicit = env.get("AGENTOS_DATABASE_URL")
    if explicit:
        from sqlalchemy.engine import make_url

        return make_url(explicit)
    return URL.create(
        "postgresql+psycopg",
        username=env.get("AGENTOS_DATABASE_USER", "identity"),
        password=read_secret(secrets_dir / "db_password"),
        host=env.get("AGENTOS_DATABASE_HOST", "postgres"),
        port=int(env.get("AGENTOS_DATABASE_PORT", "5432")),
        database=env.get("AGENTOS_DATABASE_NAME", "identity"),
    )
