import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from agentos_service_kit import read_secret
from sqlalchemy import URL

MODULE_ID = "studio"
ENTITLEMENT = "studio"
PACKAGE_DIR = Path(__file__).resolve().parent
LIVE_PROVIDERS = "openai,anthropic"
# Sample data, offered only with AGENTOS_SAMPLE_DATA=on (the test stacks): the deterministic
# `local` provider and runtime's synthetic `catalog.search` tool.
SAMPLE_PROVIDERS = f"local,{LIVE_PROVIDERS}"
SAMPLE_TOOLS = "catalog.search"


def _names(value: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys(name.strip() for name in value.split(",") if name.strip()))


@dataclass(frozen=True, slots=True)
class Settings:
    env: str
    secrets_dir: Path
    identity_url: str
    licensing_url: str
    registry_url: str
    database_url: str | None
    database_host: str
    database_port: int
    database_name: str
    database_user: str
    log_level: str
    manifest_path: Path
    tools: tuple[str, ...] = ()
    providers: tuple[str, ...] = _names(LIVE_PROVIDERS)

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> "Settings":
        env = os.environ if environ is None else environ
        sample_data = env.get("AGENTOS_SAMPLE_DATA") or "off"
        if sample_data not in ("on", "off"):
            raise ValueError("AGENTOS_SAMPLE_DATA must be on or off")
        samples = sample_data == "on"
        return cls(
            env=env.get("AGENTOS_ENV", "development"),
            secrets_dir=Path(env.get("AGENTOS_SECRETS_DIR", "/run/agentos")),
            identity_url=env.get("AGENTOS_IDENTITY_URL", "http://identity:8000"),
            licensing_url=env.get("AGENTOS_LICENSING_URL", "http://licensing:8000"),
            registry_url=env.get("AGENTOS_REGISTRY_URL", "http://registry:8000"),
            database_url=env.get("AGENTOS_DATABASE_URL") or None,
            database_host=env.get("AGENTOS_DATABASE_HOST", "postgres"),
            database_port=int(env.get("AGENTOS_DATABASE_PORT", "5432")),
            database_name=env.get("AGENTOS_DATABASE_NAME", "studio"),
            database_user=env.get("AGENTOS_DATABASE_USER", "studio"),
            log_level=env.get("AGENTOS_LOG_LEVEL", "INFO"),
            manifest_path=Path(
                env.get("AGENTOS_MANIFEST", str(PACKAGE_DIR.parents[1] / "module.yaml"))
            ),
            tools=_names(env.get("AGENTOS_STUDIO_TOOLS", SAMPLE_TOOLS if samples else "")),
            providers=_names(
                env.get("AGENTOS_STUDIO_PROVIDERS", SAMPLE_PROVIDERS if samples else LIVE_PROVIDERS)
            ),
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
