import json
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from uuid import UUID

from agentos_service_kit import read_secret
from sqlalchemy import URL

from agentos_governance.domain.model import GovernedAction

MODULE_ID = "governance"
RequirementsSource = Literal["identity", "static"]


def parse_static_requirements(raw: str) -> dict[UUID, frozenset[GovernedAction]]:
    """`{"<tenant uuid>": ["agent.distribute"]}`: the local stand-in for the Core setting."""
    data = json.loads(raw or "{}")
    if not isinstance(data, dict):
        raise ValueError("static approval requirements must be a JSON object")
    return {
        UUID(tenant): frozenset(GovernedAction(action) for action in actions)
        for tenant, actions in data.items()
    }


@dataclass(frozen=True, slots=True)
class Settings:
    env: str = "development"
    secrets_dir: Path = Path("/run/agentos")
    database_host: str = "postgres"
    database_port: int = 5432
    database_name: str = "governance"
    database_user: str = "governance"
    nats_url: str = "nats://nats:4222"
    identity_url: str = "http://identity:8000"
    licensing_url: str = "http://licensing:8000"
    log_level: str = "INFO"
    requirements_source: RequirementsSource = "identity"
    static_requirements: str = "{}"

    @classmethod
    def from_env(cls, environ: Mapping[str, str] = os.environ) -> "Settings":
        source = environ.get("AGENTOS_GOVERNANCE_REQUIREMENTS_SOURCE", "identity")
        if source not in ("identity", "static"):
            raise ValueError("AGENTOS_GOVERNANCE_REQUIREMENTS_SOURCE must be identity or static")
        settings = cls(
            env=environ.get("AGENTOS_ENV", "development"),
            secrets_dir=Path(environ.get("AGENTOS_SECRETS_DIR", "/run/agentos")),
            database_host=environ.get("AGENTOS_DATABASE_HOST", "postgres"),
            database_port=int(environ.get("AGENTOS_DATABASE_PORT", "5432")),
            database_name=environ.get("AGENTOS_DATABASE_NAME", "governance"),
            database_user=environ.get("AGENTOS_DATABASE_USER", "governance"),
            nats_url=environ.get("AGENTOS_NATS_URL", "nats://nats:4222"),
            identity_url=environ.get("AGENTOS_IDENTITY_URL", "http://identity:8000"),
            licensing_url=environ.get("AGENTOS_LICENSING_URL", "http://licensing:8000"),
            log_level=environ.get("AGENTOS_LOG_LEVEL", "INFO"),
            requirements_source=source,  # type: ignore[arg-type]
            static_requirements=environ.get("AGENTOS_GOVERNANCE_STATIC_REQUIREMENTS", "{}"),
        )
        if settings.env == "production" and settings.requirements_source == "static":
            raise ValueError("static approval requirements are for local development only")
        parse_static_requirements(settings.static_requirements)
        return settings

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
