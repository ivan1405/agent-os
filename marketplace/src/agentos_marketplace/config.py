"""Typed settings from the environment variables Compose sets (see AGENTS.md)."""

import hashlib
import hmac
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from agentos_service_kit import read_secret
from sqlalchemy import URL

MODULE_ID = "marketplace"
_PROJECT_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True, slots=True)
class Settings:
    env: str = "development"
    secrets_dir: Path = Path("/run/agentos")
    database_host: str = "postgres"
    database_port: int = 5432
    database_name: str = "marketplace"
    database_user: str = "marketplace"
    database_url_override: str | None = None
    nats_url: str = "nats://nats:4222"
    identity_url: str = "http://identity:8000"
    licensing_url: str = "http://licensing:8000"
    registry_url: str = "http://registry:8000"
    governance_url: str = "http://governance:8000"
    approval_requirements: str = "identity"
    approval_static: str = "{}"
    log_level: str = "INFO"
    manifest_path: Path = _PROJECT_ROOT / "module.yaml"
    migrations_dir: Path = _PROJECT_ROOT / "migrations"
    resync_seconds: float = 300.0

    @classmethod
    def from_env(cls, environ: Mapping[str, str] = os.environ) -> "Settings":
        defaults = cls()
        return cls(
            env=environ.get("AGENTOS_ENV", defaults.env),
            secrets_dir=Path(environ.get("AGENTOS_SECRETS_DIR", str(defaults.secrets_dir))),
            database_host=environ.get("AGENTOS_DATABASE_HOST", defaults.database_host),
            database_port=int(environ.get("AGENTOS_DATABASE_PORT", str(defaults.database_port))),
            database_name=environ.get("AGENTOS_DATABASE_NAME", defaults.database_name),
            database_user=environ.get("AGENTOS_DATABASE_USER", defaults.database_user),
            database_url_override=environ.get("AGENTOS_DATABASE_URL") or None,
            nats_url=environ.get("AGENTOS_NATS_URL", defaults.nats_url),
            identity_url=environ.get("AGENTOS_IDENTITY_URL", defaults.identity_url),
            licensing_url=environ.get("AGENTOS_LICENSING_URL", defaults.licensing_url),
            registry_url=environ.get("AGENTOS_REGISTRY_URL", defaults.registry_url),
            governance_url=environ.get("AGENTOS_GOVERNANCE_URL", defaults.governance_url),
            approval_requirements=environ.get(
                "AGENTOS_APPROVAL_REQUIREMENTS", defaults.approval_requirements
            ),
            approval_static=environ.get("AGENTOS_APPROVAL_STATIC", defaults.approval_static),
            log_level=environ.get("AGENTOS_LOG_LEVEL", defaults.log_level),
            manifest_path=Path(environ.get("AGENTOS_MODULE_MANIFEST", str(defaults.manifest_path))),
            migrations_dir=Path(
                environ.get("AGENTOS_MIGRATIONS_DIR", str(defaults.migrations_dir))
            ),
            resync_seconds=float(
                environ.get("AGENTOS_MARKETPLACE_RESYNC_SECONDS", str(defaults.resync_seconds))
            ),
        )

    @property
    def jwks_url(self) -> str:
        return f"{self.identity_url.rstrip('/')}/internal/v1/jwks"

    def database_url(self) -> str:
        if self.database_url_override:
            return self.database_url_override
        return URL.create(
            "postgresql+psycopg",
            username=self.database_user,
            password=read_secret(self.secrets_dir / "db_password"),
            host=self.database_host,
            port=self.database_port,
            database=self.database_name,
        ).render_as_string(hide_password=False)

    def service_secret(self) -> str:
        return read_secret(self.secrets_dir / "service_secret")

    def broker_password(self) -> str:
        return read_secret(self.secrets_dir / "broker_password")

    def cursor_key(self) -> bytes:
        secret = self.service_secret().encode()
        return hmac.new(secret, b"agentos-marketplace-cursors", hashlib.sha256).digest()
