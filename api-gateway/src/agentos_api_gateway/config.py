import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from agentos_service_kit import read_secret

from agentos_api_gateway import SERVICE_ID

MIB = 1024 * 1024


@dataclass(frozen=True)
class Settings:
    env: str = "production"
    module_id: str = SERVICE_ID
    secrets_dir: Path = Path("/run/agentos")
    catalog_path: Path = Path("/app/catalog.json")
    identity_url: str = "http://identity:8000"
    licensing_url: str = "http://licensing:8000"
    frontend_url: str | None = "http://frontend:8000"
    distribution_url: str = "http://distribution:8000"
    allowed_origins: frozenset[str] = frozenset()
    max_body_bytes: int = 10 * MIB
    connect_timeout_seconds: float = 2.0
    read_timeout_seconds: float = 60.0
    readiness_ttl_seconds: float = 5.0
    log_level: str = "INFO"

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> "Settings":
        env = os.environ if environ is None else environ
        frontend = env.get("AGENTOS_FRONTEND_URL", cls.frontend_url or "").strip().rstrip("/")
        origins = env.get("AGENTOS_ALLOWED_ORIGINS", "")
        return cls(
            env=env.get("AGENTOS_ENV", "production"),
            module_id=env.get("AGENTOS_MODULE_ID", SERVICE_ID),
            secrets_dir=Path(env.get("AGENTOS_SECRETS_DIR", "/run/agentos")),
            catalog_path=Path(env.get("AGENTOS_CATALOG", "/app/catalog.json")),
            identity_url=env.get("AGENTOS_IDENTITY_URL", cls.identity_url).rstrip("/"),
            licensing_url=env.get("AGENTOS_LICENSING_URL", cls.licensing_url).rstrip("/"),
            frontend_url=frontend or None,
            distribution_url=env.get("AGENTOS_DISTRIBUTION_URL", cls.distribution_url).rstrip("/"),
            allowed_origins=frozenset(
                origin.strip().rstrip("/") for origin in origins.split(",") if origin.strip()
            ),
            max_body_bytes=int(env.get("AGENTOS_GATEWAY_MAX_BODY_BYTES", str(10 * MIB))),
            read_timeout_seconds=float(env.get("AGENTOS_GATEWAY_READ_TIMEOUT", "60")),
            readiness_ttl_seconds=float(env.get("AGENTOS_GATEWAY_READINESS_TTL", "5")),
            log_level=env.get("AGENTOS_LOG_LEVEL", "INFO"),
        )

    def service_secret(self) -> str:
        return read_secret(self.secrets_dir / "service_secret")
