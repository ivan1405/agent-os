import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from agentos_service_kit import read_secret
from sqlalchemy.engine import URL, make_url


@dataclass(frozen=True)
class Settings:
    env: str
    secrets_dir: Path
    database_url: URL
    manifest_path: Path
    catalog_path: Path
    identity_url: str
    nats_url: str
    log_level: str = "INFO"
    expiry_interval_seconds: float = 30.0
    dev_licenses: str = "none"
    dev_accounts_path: Path = Path("/app/dev-accounts.json")
    sample_data: bool = False

    @property
    def development(self) -> bool:
        return self.env == "development"

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> "Settings":
        env = os.environ if environ is None else environ
        secrets_dir = Path(env.get("AGENTOS_SECRETS_DIR", "/run/agentos"))
        dev_licenses = env.get("AGENTOS_DEV_LICENSES", "none")
        if dev_licenses not in ("all", "none"):
            raise ValueError("AGENTOS_DEV_LICENSES must be 'all' or 'none'")
        samples = env.get("AGENTOS_SAMPLE_DATA") or "off"
        if samples not in ("on", "off"):
            raise ValueError("AGENTOS_SAMPLE_DATA must be on or off")
        return cls(
            env=env.get("AGENTOS_ENV", "production"),
            secrets_dir=secrets_dir,
            database_url=database_url(env, secrets_dir),
            manifest_path=Path(env.get("AGENTOS_MANIFEST", "/app/module.yaml")),
            catalog_path=Path(env.get("AGENTOS_CATALOG", "/app/catalog.json")),
            identity_url=env.get("AGENTOS_IDENTITY_URL", "http://identity:8000"),
            nats_url=env.get("AGENTOS_NATS_URL", "nats://nats:4222"),
            log_level=env.get("AGENTOS_LOG_LEVEL", "INFO"),
            expiry_interval_seconds=float(env.get("AGENTOS_LICENSE_EXPIRY_INTERVAL", "30")),
            dev_licenses=dev_licenses,
            dev_accounts_path=Path(env.get("AGENTOS_DEV_ACCOUNTS", "/app/dev-accounts.json")),
            sample_data=samples == "on",
        )

    def broker_password(self) -> str:
        return read_secret(self.secrets_dir / "broker_password")

    def service_secret(self) -> str:
        return read_secret(self.secrets_dir / "service_secret")


def database_url(env: Mapping[str, str], secrets_dir: Path) -> URL:
    """AGENTOS_DATABASE_URL wins (tests); otherwise the provisioned role and its password file."""
    explicit = env.get("AGENTOS_DATABASE_URL")
    if explicit:
        return make_url(explicit)
    return URL.create(
        "postgresql+psycopg",
        username=env.get("AGENTOS_DATABASE_USER", "licensing"),
        password=read_secret(secrets_dir / "db_password"),
        host=env.get("AGENTOS_DATABASE_HOST", "postgres"),
        port=int(env.get("AGENTOS_DATABASE_PORT", "5432")),
        database=env.get("AGENTOS_DATABASE_NAME", "licensing"),
    )
