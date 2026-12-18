import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote

from agentos_service_kit import read_secret

_MODULE_ROOT = Path(__file__).resolve().parents[2]
_DEFAULT_HOSTS = (
    "127.0.0.1:*",
    "localhost:*",
    "[::1]:*",
    "distribution:*",
    "api-gateway:*",
)


def _flag(value: str | None, default: bool) -> bool:
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True, slots=True)
class Settings:
    env: str = "development"
    module_id: str = "distribution"
    log_level: str = "INFO"
    secrets_dir: Path = Path("/run/agentos")
    database_url: str | None = None
    database_host: str = "postgres"
    database_port: int = 5432
    database_name: str = "distribution"
    database_user: str = "distribution"
    nats_url: str = "nats://nats:4222"
    events_enabled: bool = True
    identity_url: str = "http://identity:8000"
    licensing_url: str = "http://licensing:8000"
    registry_url: str = "http://registry:8000"
    governance_url: str = "http://governance:8000"
    runtime_url: str = "http://runtime:8000"
    manifest_path: Path = _MODULE_ROOT / "module.yaml"
    migrations_path: Path = _MODULE_ROOT / "migrations"
    local_credentials: bool = True
    external_calls: bool = False
    local_mcp_url: str = "http://127.0.0.1:8000/mcp/v1"
    public_mcp_url: str = "http://localhost:8080/mcp/v1"
    allowed_hosts: tuple[str, ...] = field(default=_DEFAULT_HOSTS)
    credential_ttl_days: int = 30
    max_input_bytes: int = 64 * 1024
    max_output_bytes: int = 16 * 1024
    max_schema_bytes: int = 16 * 1024
    max_discovered_agents: int = 25
    run_wait_seconds: float = 20.0

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Settings":
        source = os.environ if env is None else env
        defaults = cls()
        mode = source.get("AGENTOS_ENV", defaults.env)
        hosts = source.get("AGENTOS_DISTRIBUTION_ALLOWED_HOSTS")
        return cls(
            env=mode,
            module_id=source.get("AGENTOS_MODULE_ID", defaults.module_id),
            log_level=source.get("AGENTOS_LOG_LEVEL", defaults.log_level),
            secrets_dir=Path(source.get("AGENTOS_SECRETS_DIR", str(defaults.secrets_dir))),
            database_url=source.get("AGENTOS_DATABASE_URL") or None,
            database_host=source.get("AGENTOS_DATABASE_HOST", defaults.database_host),
            database_port=int(source.get("AGENTOS_DATABASE_PORT", str(defaults.database_port))),
            database_name=source.get("AGENTOS_DATABASE_NAME", defaults.database_name),
            database_user=source.get("AGENTOS_DATABASE_USER", defaults.database_user),
            nats_url=source.get("AGENTOS_NATS_URL", defaults.nats_url),
            events_enabled=_flag(source.get("AGENTOS_DISTRIBUTION_EVENTS"), True),
            identity_url=source.get("AGENTOS_IDENTITY_URL", defaults.identity_url),
            licensing_url=source.get("AGENTOS_LICENSING_URL", defaults.licensing_url),
            registry_url=source.get("AGENTOS_REGISTRY_URL", defaults.registry_url),
            governance_url=source.get("AGENTOS_GOVERNANCE_URL", defaults.governance_url),
            runtime_url=source.get("AGENTOS_RUNTIME_URL", defaults.runtime_url),
            manifest_path=Path(source.get("AGENTOS_MANIFEST_PATH", str(defaults.manifest_path))),
            migrations_path=Path(
                source.get("AGENTOS_MIGRATIONS_PATH", str(defaults.migrations_path))
            ),
            local_credentials=_flag(
                source.get("AGENTOS_DISTRIBUTION_LOCAL_CREDENTIALS"), mode != "production"
            ),
            external_calls=_flag(source.get("AGENTOS_DISTRIBUTION_EXTERNAL_CALLS"), False),
            local_mcp_url=source.get("AGENTOS_DISTRIBUTION_LOCAL_MCP_URL", defaults.local_mcp_url),
            public_mcp_url=source.get(
                "AGENTOS_DISTRIBUTION_PUBLIC_MCP_URL", defaults.public_mcp_url
            ),
            allowed_hosts=(
                tuple(item.strip() for item in hosts.split(",") if item.strip())
                if hosts
                else defaults.allowed_hosts
            ),
        )

    def resolved_database_url(self) -> str:
        """SQLAlchemy URL (psycopg driver); the password comes from the secrets directory."""
        if self.database_url:
            return self.database_url
        password = quote(read_secret(self.secrets_dir / "db_password"), safe="")
        return (
            f"postgresql+psycopg://{self.database_user}:{password}"
            f"@{self.database_host}:{self.database_port}/{self.database_name}"
        )

    def service_secret(self) -> str:
        return read_secret(self.secrets_dir / "service_secret")

    def broker_password(self) -> str:
        return read_secret(self.secrets_dir / "broker_password")
