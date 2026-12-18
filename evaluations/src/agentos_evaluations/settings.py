import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from agentos_service_kit import read_secret
from sqlalchemy import URL

MODULE_ID = "evaluations"


@dataclass(frozen=True, slots=True)
class Settings:
    env: str = "development"
    secrets_dir: Path = Path("/run/agentos")
    database_host: str = "postgres"
    database_port: int = 5432
    database_name: str = "evaluations"
    database_user: str = "evaluations"
    nats_url: str = "nats://nats:4222"
    identity_url: str = "http://identity:8000"
    licensing_url: str = "http://licensing:8000"
    runtime_url: str = "http://runtime:8000"
    log_level: str = "INFO"

    @classmethod
    def from_env(cls, environ: Mapping[str, str] = os.environ) -> "Settings":
        return cls(
            env=environ.get("AGENTOS_ENV", "development"),
            secrets_dir=Path(environ.get("AGENTOS_SECRETS_DIR", "/run/agentos")),
            database_host=environ.get("AGENTOS_DATABASE_HOST", "postgres"),
            database_port=int(environ.get("AGENTOS_DATABASE_PORT", "5432")),
            database_name=environ.get("AGENTOS_DATABASE_NAME", "evaluations"),
            database_user=environ.get("AGENTOS_DATABASE_USER", "evaluations"),
            nats_url=environ.get("AGENTOS_NATS_URL", "nats://nats:4222"),
            identity_url=environ.get("AGENTOS_IDENTITY_URL", "http://identity:8000"),
            licensing_url=environ.get("AGENTOS_LICENSING_URL", "http://licensing:8000"),
            runtime_url=environ.get("AGENTOS_RUNTIME_URL", "http://runtime:8000"),
            log_level=environ.get("AGENTOS_LOG_LEVEL", "INFO"),
        )

    def secret(self, name: str) -> str:
        return read_secret(self.secrets_dir / name)

    def database_url(self) -> URL:
        return URL.create(
            "postgresql+psycopg",
            username=self.database_user,
            password=self.secret("db_password"),
            host=self.database_host,
            port=self.database_port,
            database=self.database_name,
        )
