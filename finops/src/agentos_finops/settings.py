import os
from dataclasses import dataclass, field
from pathlib import Path

from agentos_service_kit import read_secret
from sqlalchemy import URL

MODULE_ID = "finops"


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


def _sources(raw: str) -> dict[str, str]:
    """'ingestion=http://ingestion:8000,runtime=http://runtime:8000' -> {name: url}."""
    sources: dict[str, str] = {}
    for item in filter(None, (part.strip() for part in raw.split(","))):
        name, _, url = item.partition("=")
        if not name or not url:
            raise ValueError("AGENTOS_FINOPS_USAGE_SOURCES entries must look like name=url")
        sources[name.strip()] = url.strip()
    return sources


def _switch(name: str, default: str) -> bool:
    value = _env(name, default)
    if value not in ("on", "off"):
        raise ValueError(f"{name} must be on or off")
    return value == "on"


@dataclass(frozen=True)
class Settings:
    env: str
    secrets_dir: Path
    database_host: str
    database_port: int
    database_name: str
    database_user: str
    nats_url: str
    identity_url: str
    licensing_url: str
    log_level: str
    manifest_path: Path
    usage_sources: dict[str, str] = field(default_factory=dict)
    max_window_days: int = 400
    list_prices: bool = True

    @classmethod
    def from_env(cls) -> "Settings":
        underscored = MODULE_ID.replace("-", "_")
        return cls(
            env=_env("AGENTOS_ENV", "development"),
            secrets_dir=Path(_env("AGENTOS_SECRETS_DIR", "/run/agentos")),
            database_host=_env("AGENTOS_DATABASE_HOST", "postgres"),
            database_port=int(_env("AGENTOS_DATABASE_PORT", "5432")),
            database_name=_env("AGENTOS_DATABASE_NAME", underscored),
            database_user=_env("AGENTOS_DATABASE_USER", underscored),
            nats_url=_env("AGENTOS_NATS_URL", "nats://nats:4222"),
            identity_url=_env("AGENTOS_IDENTITY_URL", "http://identity:8000"),
            licensing_url=_env("AGENTOS_LICENSING_URL", "http://licensing:8000"),
            log_level=_env("AGENTOS_LOG_LEVEL", "INFO"),
            manifest_path=Path(_env("AGENTOS_MODULE_MANIFEST", "module.yaml")),
            usage_sources=_sources(
                _env(
                    "AGENTOS_FINOPS_USAGE_SOURCES",
                    "ingestion=http://ingestion:8000,runtime=http://runtime:8000",
                )
            ),
            max_window_days=int(_env("AGENTOS_FINOPS_MAX_WINDOW_DAYS", "400")),
            list_prices=_switch("AGENTOS_FINOPS_LIST_PRICES", "on"),
        )

    def secret(self, name: str) -> str:
        return read_secret(self.secrets_dir / name)

    def database_url(self) -> URL:
        if url := os.environ.get("AGENTOS_DATABASE_URL"):
            from sqlalchemy import make_url

            return make_url(url)
        return URL.create(
            "postgresql+psycopg",
            username=self.database_user,
            password=self.secret("db_password"),
            host=self.database_host,
            port=self.database_port,
            database=self.database_name,
        )
