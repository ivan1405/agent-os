"""Typed settings read from the environment that Compose sets (see AGENTS.md)."""

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, cast
from urllib.parse import urlsplit
from uuid import UUID, uuid5

from agentos_ingestion.domain.records import ToolKind

MODULE_ID = "ingestion"
_MODULE_ROOT = Path(__file__).resolve().parents[2]
MiB = 1024 * 1024


class ConfigError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class RootConfig:
    """An approved, read-only source root. `tenants` None means every tenant may bind it.
    `owner` is the user id of the person whose machine the folder belongs to; sources bound to
    the root are imported on their behalf (`imported_by`)."""

    name: str
    kind: ToolKind
    path: Path
    tenants: frozenset[UUID] | None = None
    fixtures: bool = False
    owner: str | None = None

    def authorizes(self, tenant_id: UUID) -> bool:
        return self.tenants is None or tenant_id in self.tenants


@dataclass(frozen=True, slots=True)
class Limits:
    max_file_bytes: int = 256 * MiB
    max_record_bytes: int = 8 * MiB
    max_files_per_source: int = 10_000
    max_depth: int = 6
    lines_per_transaction: int = 1_000
    settle_seconds: float = 30.0


@dataclass(frozen=True, slots=True)
class OAuthClient:
    """A provider OAuth app registered by the platform administrator."""

    client_id: str
    client_secret: str = field(repr=False)


LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


@dataclass(frozen=True, slots=True)
class Settings:
    env: Literal["development", "production"] = "development"
    database_host: str = "postgres"
    database_port: int = 5432
    database_name: str = "ingestion"
    database_user: str = "ingestion"
    secrets_dir: Path = Path("/run/agentos")
    nats_url: str = "nats://nats:4222"
    identity_url: str = "http://identity:8000"
    licensing_url: str = "http://licensing:8000"
    log_level: str = "INFO"
    manifest_path: Path = _MODULE_ROOT / "module.yaml"
    migrations_path: Path = _MODULE_ROOT / "migrations"
    roots: tuple[RootConfig, ...] = field(default_factory=tuple)
    limits: Limits = field(default_factory=Limits)
    poll_seconds: float = 5.0
    source_poll_seconds: int = 60
    public_url: str = "http://localhost:8080"
    oauth_clients: dict[str, OAuthClient] = field(default_factory=dict)

    def database_url(self, password: str) -> str:
        from sqlalchemy.engine import URL

        return URL.create(
            "postgresql+psycopg",
            username=self.database_user,
            password=password,
            host=self.database_host,
            port=self.database_port,
            database=self.database_name,
        ).render_as_string(hide_password=False)


def fixture_roots(fixtures_path: Path) -> tuple[RootConfig, ...]:
    return (
        RootConfig(
            "fixtures-claude-code", "claude_code", fixtures_path / "claude_code", None, True
        ),
        RootConfig("fixtures-codex", "codex", fixtures_path / "codex", None, True),
    )


# Identity derives a new development account's id from its e-mail with this namespace
# (identity/adapters/seed.py), so the e-mail names the same user id across resets. An account
# that already existed under another id needs its user id configured instead.
DEVELOPER_IDS = UUID("5d1e7c42-8b0a-4f6e-9c3d-2a7b4e6f8a10")


def parse_owner(raw: str | None) -> str | None:
    """A root owner: a user id, or the e-mail of the development account identity seeds."""
    value = (raw or "").strip()
    if not value:
        return None
    try:
        return str(UUID(value))
    except ValueError:
        pass
    email = value.lower()
    local, at, domain = email.partition("@")
    if not (local and at and domain) or any(c.isspace() for c in email):
        raise ConfigError("a root owner must be a user id or an e-mail address")
    return str(uuid5(DEVELOPER_IDS, email))


def parse_roots(raw: str) -> tuple[RootConfig, ...]:
    """Parse AGENTOS_INGESTION_ROOTS: a JSON list of {name, kind, path, tenants?, owner?}."""
    if not raw.strip():
        return ()
    try:
        items = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ConfigError("AGENTOS_INGESTION_ROOTS is not valid JSON") from exc
    if not isinstance(items, list):
        raise ConfigError("AGENTOS_INGESTION_ROOTS must be a JSON list")
    roots: list[RootConfig] = []
    for item in items:
        if not isinstance(item, dict):
            raise ConfigError("each root must be an object")
        name, kind, path = item.get("name"), item.get("kind"), item.get("path")
        if not isinstance(name, str) or not name or name.startswith("fixtures-"):
            raise ConfigError("root name must be a non-empty string not starting with fixtures-")
        if kind not in ("claude_code", "codex", "copilot"):
            raise ConfigError(f"root {name}: kind must be claude_code, codex or copilot")
        if not isinstance(path, str) or not path.startswith("/"):
            raise ConfigError(f"root {name}: path must be absolute")
        tenants_raw = item.get("tenants")
        tenants: frozenset[UUID] | None = None
        if tenants_raw is not None:
            if not isinstance(tenants_raw, list) or not tenants_raw:
                raise ConfigError(f"root {name}: tenants must be a non-empty list of UUIDs")
            try:
                tenants = frozenset(UUID(str(value)) for value in tenants_raw)
            except ValueError as exc:
                raise ConfigError(f"root {name}: tenants must be UUIDs") from exc
        owner = item.get("owner")
        if owner is not None and not isinstance(owner, str):
            raise ConfigError(f"root {name}: owner must be a string")
        roots.append(
            RootConfig(name, cast(ToolKind, kind), Path(path), tenants, False, parse_owner(owner))
        )
    names = [root.name for root in roots]
    if len(set(names)) != len(names):
        raise ConfigError("root names must be unique")
    return tuple(roots)


# One read-only mount per tool, set by the overlays in ingestion/sources/.
TOOL_ROOTS: tuple[tuple[str, ToolKind, str], ...] = (
    ("AGENTOS_INGESTION_CLAUDE_CODE_ROOT", "claude_code", "claude-code"),
    ("AGENTOS_INGESTION_CODEX_ROOT", "codex", "codex"),
    ("AGENTOS_INGESTION_COPILOT_ROOT", "copilot", "copilot"),
)


def tool_roots(env: dict[str, str]) -> tuple[RootConfig, ...]:
    """Roots from the per-tool variables, approved for AGENTOS_INGESTION_SOURCE_TENANTS and
    owned by AGENTOS_INGESTION_SOURCE_OWNER (the person running the stack)."""
    configured = [(kind, name, env[key]) for key, kind, name in TOOL_ROOTS if env.get(key)]
    if not configured:
        return ()
    raw_tenants = [
        value.strip() for value in env.get("AGENTOS_INGESTION_SOURCE_TENANTS", "").split(",")
    ]
    if not any(raw_tenants):
        raise ConfigError("AGENTOS_INGESTION_SOURCE_TENANTS is required for real session roots")
    try:
        tenants = frozenset(UUID(value) for value in raw_tenants if value)
    except ValueError as exc:
        raise ConfigError("AGENTOS_INGESTION_SOURCE_TENANTS must be UUIDs") from exc
    owner = parse_owner(env.get("AGENTOS_INGESTION_SOURCE_OWNER"))
    roots: list[RootConfig] = []
    for kind, name, path in configured:
        if not path.startswith("/"):
            raise ConfigError(f"root {name}: path must be absolute")
        roots.append(RootConfig(name, kind, Path(path), tenants, False, owner))
    return tuple(roots)


def parse_public_url(raw: str) -> str:
    """The browser origin of Agent OS, used to build OAuth redirect URIs (HTTPS or loopback)."""
    value = raw.strip().rstrip("/")
    parts = urlsplit(value)
    host = (parts.hostname or "").lower()
    secure = parts.scheme == "https" or (parts.scheme == "http" and host in LOOPBACK_HOSTS)
    if not secure or not parts.hostname or parts.path or parts.query or parts.fragment:
        raise ConfigError(
            "AGENTOS_PUBLIC_URL must be an https:// origin (http:// only for localhost)"
        )
    if parts.username or parts.password:
        raise ConfigError("AGENTOS_PUBLIC_URL must not contain credentials")
    return value


# Provider OAuth apps: kind -> environment prefix. Secrets come from the variable or a file.
OAUTH_PROVIDERS: tuple[tuple[str, str], ...] = (
    ("copilot_studio", "AGENTOS_INGESTION_MICROSOFT"),
    ("github_copilot", "AGENTOS_INGESTION_GITHUB"),
)


def oauth_clients(env: dict[str, str]) -> dict[str, OAuthClient]:
    clients: dict[str, OAuthClient] = {}
    for kind, prefix in OAUTH_PROVIDERS:
        client_id = env.get(f"{prefix}_CLIENT_ID", "").strip()
        secret = env.get(f"{prefix}_CLIENT_SECRET", "").strip()
        secret_file = env.get(f"{prefix}_CLIENT_SECRET_FILE", "").strip()
        if secret_file and not secret:
            try:
                secret = Path(secret_file).read_text(encoding="utf-8").strip()
            except OSError as exc:
                raise ConfigError(f"{prefix}_CLIENT_SECRET_FILE is not readable") from exc
        if not client_id and not secret:
            continue
        if not client_id or not secret:
            raise ConfigError(f"{prefix}_CLIENT_ID and a client secret must be set together")
        clients[kind] = OAuthClient(client_id, secret)
    return clients


def _int(env: dict[str, str], key: str, default: int) -> int:
    value = env.get(key)
    return default if value in (None, "") else int(value)


def load_settings(environ: dict[str, str] | None = None) -> Settings:
    env = dict(os.environ if environ is None else environ)
    fixtures_path = Path(env.get("AGENTOS_INGESTION_FIXTURES_DIR", str(_MODULE_ROOT / "fixtures")))
    roots = parse_roots(env.get("AGENTOS_INGESTION_ROOTS", "")) + tool_roots(env)
    names = [root.name for root in roots]
    if len(set(names)) != len(names):
        raise ConfigError("root names must be unique")
    samples = env.get("AGENTOS_SAMPLE_DATA") or "off"
    if samples not in ("on", "off"):
        raise ConfigError("AGENTOS_SAMPLE_DATA must be on or off")
    fixtures = env.get("AGENTOS_INGESTION_FIXTURES") or samples
    if fixtures not in ("on", "off", "auto"):
        raise ConfigError("AGENTOS_INGESTION_FIXTURES must be on, off or auto")
    # The synthetic samples follow AGENTOS_SAMPLE_DATA (off by default); auto offers them only
    # while no real folder is connected.
    if fixtures == "on" or (fixtures == "auto" and not roots):
        roots = fixture_roots(fixtures_path) + roots
    defaults = Limits()
    limits = Limits(
        max_file_bytes=_int(env, "AGENTOS_INGESTION_MAX_FILE_BYTES", defaults.max_file_bytes),
        max_record_bytes=_int(env, "AGENTOS_INGESTION_MAX_RECORD_BYTES", defaults.max_record_bytes),
        max_files_per_source=_int(
            env, "AGENTOS_INGESTION_MAX_FILES", defaults.max_files_per_source
        ),
        max_depth=_int(env, "AGENTOS_INGESTION_MAX_DEPTH", defaults.max_depth),
        lines_per_transaction=defaults.lines_per_transaction,
        settle_seconds=float(
            env.get("AGENTOS_INGESTION_SETTLE_SECONDS", str(defaults.settle_seconds))
        ),
    )
    app_env = env.get("AGENTOS_ENV", "development")
    if app_env not in ("development", "production"):
        raise ConfigError("AGENTOS_ENV must be development or production")
    return Settings(
        env=cast(Literal["development", "production"], app_env),
        database_host=env.get("AGENTOS_DATABASE_HOST", "postgres"),
        database_port=_int(env, "AGENTOS_DATABASE_PORT", 5432),
        database_name=env.get("AGENTOS_DATABASE_NAME", "ingestion"),
        database_user=env.get("AGENTOS_DATABASE_USER", "ingestion"),
        secrets_dir=Path(env.get("AGENTOS_SECRETS_DIR", "/run/agentos")),
        nats_url=env.get("AGENTOS_NATS_URL", "nats://nats:4222"),
        identity_url=env.get("AGENTOS_IDENTITY_URL", "http://identity:8000"),
        licensing_url=env.get("AGENTOS_LICENSING_URL", "http://licensing:8000"),
        log_level=env.get("AGENTOS_LOG_LEVEL", "INFO"),
        manifest_path=Path(env.get("AGENTOS_MODULE_MANIFEST", str(_MODULE_ROOT / "module.yaml"))),
        migrations_path=Path(
            env.get("AGENTOS_INGESTION_MIGRATIONS", str(_MODULE_ROOT / "migrations"))
        ),
        roots=roots,
        limits=limits,
        poll_seconds=float(env.get("AGENTOS_INGESTION_POLL_SECONDS", "5")),
        source_poll_seconds=_int(env, "AGENTOS_INGESTION_SOURCE_POLL_SECONDS", 60),
        public_url=parse_public_url(env.get("AGENTOS_PUBLIC_URL") or "http://localhost:8080"),
        oauth_clients=oauth_clients(env),
    )
