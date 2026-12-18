import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from agentos_service_kit import read_secret
from sqlalchemy import URL

MODULE_ID = "runtime"
ENTITLEMENT = "runtime"
PACKAGE_DIR = Path(__file__).resolve().parent


@dataclass(frozen=True, slots=True)
class Settings:
    env: str
    secrets_dir: Path
    identity_url: str
    licensing_url: str
    registry_url: str
    governance_url: str
    model_gateway_url: str
    nats_url: str
    database_url: str | None
    database_host: str
    database_port: int
    database_name: str
    database_user: str
    log_level: str
    manifest_path: Path
    rate_card_path: Path
    worker_concurrency: int = 4
    sse_poll_seconds: float = 0.5
    sse_keepalive_seconds: float = 15.0

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> "Settings":
        env = os.environ if environ is None else environ
        return cls(
            env=env.get("AGENTOS_ENV", "development"),
            secrets_dir=Path(env.get("AGENTOS_SECRETS_DIR", "/run/agentos")),
            identity_url=env.get("AGENTOS_IDENTITY_URL", "http://identity:8000"),
            licensing_url=env.get("AGENTOS_LICENSING_URL", "http://licensing:8000"),
            registry_url=env.get("AGENTOS_REGISTRY_URL", "http://registry:8000"),
            governance_url=env.get("AGENTOS_GOVERNANCE_URL", "http://governance:8000"),
            model_gateway_url=env.get("AGENTOS_MODEL_GATEWAY_URL", "http://model-gateway:8000"),
            nats_url=env.get("AGENTOS_NATS_URL", "nats://nats:4222"),
            database_url=env.get("AGENTOS_DATABASE_URL") or None,
            database_host=env.get("AGENTOS_DATABASE_HOST", "postgres"),
            database_port=int(env.get("AGENTOS_DATABASE_PORT", "5432")),
            database_name=env.get("AGENTOS_DATABASE_NAME", "runtime"),
            database_user=env.get("AGENTOS_DATABASE_USER", "runtime"),
            log_level=env.get("AGENTOS_LOG_LEVEL", "INFO"),
            manifest_path=Path(
                env.get("AGENTOS_MANIFEST", str(PACKAGE_DIR.parents[1] / "module.yaml"))
            ),
            rate_card_path=Path(
                env.get("AGENTOS_RUNTIME_RATE_CARD", str(PACKAGE_DIR / "data" / "rates.json"))
            ),
            worker_concurrency=int(env.get("AGENTOS_RUNTIME_WORKER_CONCURRENCY", "4")),
        )

    def database(self) -> URL | str:
        if self.database_url:
            return self.database_url
        return URL.create(
            "postgresql+psycopg",
            username=self.database_user,
            password=read_secret(self.secrets_dir / "db_password"),
            host=self.database_host,
            port=self.database_port,
            database=self.database_name,
        )
