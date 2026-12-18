import copy
import os
import shutil
import socket
import subprocess
import time
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
import jwt
import pytest
import yaml
from agentos_auth import (
    Auth,
    EntitlementClient,
    ModuleManifest,
    ServiceTokenProvider,
    TokenVerifier,
)
from agentos_messaging import EventEnvelope
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import FastAPI
from jsonschema import Draft202012Validator
from jwt.algorithms import OKPAlgorithm
from sqlalchemy import create_engine, make_url, text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from agentos_observability.adapters.cursor import CursorCodec
from agentos_observability.adapters.exports import (
    ExportPage,
    SourceNotLicensedError,
    SourceUnavailableError,
    parse_page,
)
from agentos_observability.adapters.licensing import EntitlementGate
from agentos_observability.adapters.tables import metadata
from agentos_observability.api.container import Container
from agentos_observability.main import create_app

ROOT = Path(__file__).resolve().parents[1]
KID = "test-key-1"
TENANT_A = UUID("0b7d1c3e-5a40-4c5e-9a43-1f0a7c2e9b01")
TENANT_B = UUID("5f1c2d3e-0000-4000-8000-0000000000b2")
ADMIN_A = UUID("a1000000-0000-4000-8000-000000000001")
VIEWER_A = UUID("a1000000-0000-4000-8000-000000000003")
ADMIN_B = UUID("b1000000-0000-4000-8000-000000000001")
AGENT_1 = UUID("7a1b2c3d-0000-4000-8000-00000000000a")
AGENT_2 = UUID("7a1b2c3d-0000-4000-8000-00000000000b")
NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
BILLABLE = ("input_uncached", "cache_read", "cache_write", "output")
EXPORT_SOURCE_ID = UUID("5e000000-0000-4000-8000-000000000001")
INGESTION_OPENAPI = ROOT.parent / "contracts" / "http" / "ingestion" / "v1" / "openapi.yaml"
NATS_IMAGE = os.environ.get("AGENTOS_TEST_NATS_IMAGE", "nats:2.11-alpine")


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def usage_data(
    usage_id: str = "native:run-1:step-1",
    *,
    occurred_at: str = "2026-12-10T09:00:01Z",
    kind: str = "native",
    run_id: str | None = None,
    session_id: str | None = None,
    agent_id: UUID | None = AGENT_1,
    provider: str = "anthropic",
    model: str = "claude-sonnet-4",
    input_uncached: int | None = 1000,
    cache_read: int | None = 0,
    cache_write: int | None = 0,
    output: int | None = 250,
    simulated: bool = False,
) -> dict[str, Any]:
    """Synthetic usage.recorded.v1 (1.1) data; no prompts, outputs or paths. A None token count
    is a category the source did not report."""
    data: dict[str, Any] = {
        "usage_id": usage_id,
        "source": {
            "kind": kind,
            "run_id": run_id,
            "session_id": session_id,
            "agent_id": str(agent_id) if agent_id else None,
            "agent_version": 1 if agent_id else None,
            "simulated": simulated,
        },
        "occurred_at": occurred_at,
        "provider": provider,
        "model": model,
        "tokens": {
            "input_uncached": input_uncached,
            "cache_read": cache_read,
            "cache_write": cache_write,
            "output": output,
            "reasoning": None,
        },
        "pricing": {
            "status": "unpriced",
            "currency": "USD",
            "rate_version": None,
            "estimated_cost": None,
        },
    }
    if missing := [name for name in BILLABLE if data["tokens"][name] is None]:
        data["missing_categories"] = missing
    return data


def usage_event(
    tenant_id: UUID = TENANT_A, producer: str = "runtime", **kwargs: Any
) -> EventEnvelope:
    return EventEnvelope.new(
        "usage.recorded.v1", producer=producer, tenant_id=tenant_id, data=usage_data(**kwargs)
    )


def run_event(
    tenant_id: UUID = TENANT_A,
    *,
    run_id: str = "run-1",
    status: str = "succeeded",
    started_at: str = "2026-12-10T09:00:00Z",
    duration_ms: int = 2000,
    agent_id: UUID = AGENT_1,
    usage_ids: list[str] | None = None,
) -> EventEnvelope:
    started = datetime.fromisoformat(started_at)
    return EventEnvelope.new(
        "run.completed.v1",
        producer="runtime",
        tenant_id=tenant_id,
        data={
            "run_id": run_id,
            "agent_id": str(agent_id),
            "agent_version": 1,
            "status": status,
            "mode": "api",
            "started_at": started_at,
            "finished_at": _iso(started + timedelta(milliseconds=duration_ms)),
            "tool_call_count": 0,
            "usage_ids": usage_ids if usage_ids is not None else [f"native:{run_id}:step-1"],
            "error_code": None if status == "succeeded" else f"run_{status}",
        },
    )


def session_event(
    tenant_id: UUID = TENANT_A,
    *,
    session_id: str = "claude_code:sess-1",
    source: str = "claude_code",
    revision: int = 1,
    started_at: str = "2026-12-11T08:00:00Z",
    ended_at: str | None = "2026-12-11T08:30:00Z",
    message_count: int = 12,
    usage_record_count: int = 2,
    models: tuple[str, ...] = ("claude-sonnet-4",),
) -> EventEnvelope:
    return EventEnvelope.new(
        "session.imported.v1",
        producer="ingestion",
        tenant_id=tenant_id,
        data={
            "session_id": session_id,
            "source": source,
            "revision": revision,
            "project_label": "synthetic-project",
            "started_at": started_at,
            "ended_at": ended_at,
            "message_count": message_count,
            "usage_record_count": usage_record_count,
            "models": list(models),
        },
    )


class FakeLicensing:
    """Identity (service tokens) and licensing (entitlements) doubles; statuses change live."""

    def __init__(self) -> None:
        self.statuses: dict[UUID, str] = {}
        self.fail = False
        self.calls = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/internal/v1/service-tokens":
            return httpx.Response(200, json={"access_token": "svc-token", "expires_in": 300})
        assert request.headers["authorization"] == "Bearer svc-token"
        prefix, tenant, entitlement = request.url.path.rsplit("/", 2)
        assert prefix == "/internal/v1/entitlements"
        assert entitlement == "observability"
        self.calls += 1
        if self.fail:
            return httpx.Response(503)
        return httpx.Response(200, json={"status": self.statuses.get(UUID(tenant), "none")})


def usage_page_schema(*, allow_native: bool = False) -> dict[str, Any]:
    """`UsagePage` from the ingestion export contract (operationId exportUsageForService).

    Runtime exposes the same path and shape for native runs, so with `allow_native` the record
    `source.kind` also accepts `native` and `source.session_id` may be null (a contract request
    until runtime publishes its OpenAPI)."""
    components = copy.deepcopy(yaml.safe_load(INGESTION_OPENAPI.read_text())["components"])
    if allow_native:
        schemas = components["schemas"]
        schemas["ToolKind"]["enum"].append("native")
        record_source = schemas["UsageRecord"]["properties"]["source"]["properties"]
        record_source["session_id"]["type"] = ["string", "null"]
    return {"$ref": "#/components/schemas/UsagePage", "components": components}


def export_record(data: dict[str, Any], sequence: int) -> dict[str, Any]:
    """usage.recorded.v1 data as the export contract's `UsageRecord` (same usage_id)."""
    source = data["source"]
    missing = [name for name in BILLABLE if data["tokens"][name] is None]
    return {
        "usage_id": data["usage_id"],
        "sequence": sequence,
        "source": {
            "kind": source["kind"],
            "session_id": source["session_id"],
            "agent_id": source["agent_id"],
            "simulated": source["simulated"],
        },
        "occurred_at": data["occurred_at"],
        "recorded_at": "2026-12-18T11:00:00Z",
        "provider": data["provider"],
        "model": data["model"],
        "invocation_id": None,
        "tokens": data["tokens"],
        "missing_categories": missing,
        "confirmed": not missing,
        "reconciliation": "per_call",
        "pricing": {
            "status": "unpriced",
            "currency": "USD",
            "rate_version": None,
            "estimated_cost": None,
        },
        "project_key": None,
        "source_id": str(EXPORT_SOURCE_ID),
    }


def usage_page(
    items: list[dict[str, Any]],
    *,
    boundary: int,
    next_cursor: str | None = None,
    complete: bool = True,
) -> dict[str, Any]:
    return {
        "items": items,
        "next_cursor": next_cursor,
        "snapshot": {"boundary": str(boundary), "as_of": "2026-12-18T12:00:00Z"},
        "coverage": {
            "complete": complete,
            "sources": [
                {
                    "source_id": str(EXPORT_SOURCE_ID),
                    "kind": "claude_code",
                    "state": "idle" if complete else "failed",
                    "last_sync_at": "2026-12-18T11:00:00Z",
                    "reason": None if complete else "last_import_failed",
                }
            ],
        },
    }


class FakeExport:
    """A source service's usage export per the exportUsageForService contract, keyed by tenant.

    Records get per-tenant sequences in list order. Every served page is validated against the
    contract's `UsagePage` schema and parsed by the production parser."""

    def __init__(
        self,
        name: str,
        records: dict[UUID, list[dict[str, Any]]] | None = None,
        *,
        page_size: int = 2,
        complete: bool = True,
        fail: str | None = None,
        not_licensed: bool = False,
    ) -> None:
        self.name = name
        self.records = records or {}
        self.page_size = page_size
        self.complete = complete
        self.fail = fail
        self.not_licensed = not_licensed
        self.requests: list[tuple[UUID, datetime, datetime, str | None]] = []
        self._validator = Draft202012Validator(usage_page_schema(allow_native=True))

    async def pages(
        self,
        tenant_id: UUID,
        from_at: datetime,
        until_at: datetime,
        since_boundary: str | None = None,
    ) -> AsyncIterator[ExportPage]:
        self.requests.append((tenant_id, from_at, until_at, since_boundary))
        if self.not_licensed:
            raise SourceNotLicensedError("module_not_licensed")
        if self.fail:
            raise SourceUnavailableError(self.fail)
        records = self.records.get(tenant_id, [])
        after = int(since_boundary) if since_boundary is not None else 0
        items = [
            export_record(data, sequence)
            for sequence, data in enumerate(records, start=1)
            if sequence > after
            and from_at <= datetime.fromisoformat(data["occurred_at"]) < until_at
        ]
        starts = list(range(0, max(len(items), 1), self.page_size))
        for number, start in enumerate(starts, start=1):
            page = usage_page(
                items[start : start + self.page_size],
                boundary=len(records),
                next_cursor=f"cursor-{number + 1}" if number < len(starts) else None,
                complete=self.complete,
            )
            self._validator.validate(page)
            yield parse_page(page)


@pytest.fixture
def signing_key() -> Ed25519PrivateKey:
    return Ed25519PrivateKey.generate()


@pytest.fixture
def jwks(signing_key: Ed25519PrivateKey) -> dict[str, Any]:
    jwk = OKPAlgorithm.to_jwk(signing_key.public_key(), as_dict=True)
    return {"keys": [{**jwk, "kid": KID, "alg": "EdDSA", "use": "sig"}]}


@pytest.fixture
def mint(signing_key: Ed25519PrivateKey) -> Callable[..., str]:
    def _mint(user: UUID = ADMIN_A, tenant: UUID | None = TENANT_A, role: str = "admin") -> str:
        now = int(time.time())
        claims: dict[str, Any] = {
            "iss": "agentos-identity",
            "aud": "agentos",
            "typ": "access",
            "sub": str(user),
            "tid": str(tenant) if tenant else None,
            "role": role,
            "op": False,
            "sid": str(uuid.uuid4()),
            "iat": now,
            "exp": now + 900,
            "jti": str(uuid.uuid4()),
        }
        return jwt.encode(claims, signing_key, algorithm="EdDSA", headers={"kid": KID})

    return _mint


@pytest.fixture
def headers(mint: Callable[..., str]) -> Callable[..., dict[str, str]]:
    def _headers(
        user: UUID = ADMIN_A, tenant: UUID | None = TENANT_A, role: str = "admin"
    ) -> dict[str, str]:
        return {"Authorization": f"Bearer {mint(user, tenant, role)}"}

    return _headers


@pytest.fixture
def licensing() -> FakeLicensing:
    return FakeLicensing()


@pytest.fixture
async def services_http(
    licensing: FakeLicensing, jwks: dict[str, Any]
) -> AsyncIterator[httpx.AsyncClient]:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/internal/v1/jwks":
            return httpx.Response(200, json=jwks)
        return licensing.handler(request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        yield client


@pytest.fixture
def gate(services_http: httpx.AsyncClient) -> EntitlementGate:
    tokens = ServiceTokenProvider(
        "http://identity:8000", "observability", "observability-secret", services_http
    )
    return EntitlementGate(
        EntitlementClient("http://licensing:8000", tokens, services_http), "observability"
    )


@pytest.fixture
def clock() -> list[datetime]:
    """Mutable test clock: tests may replace clock[0]."""
    return [NOW]


def build_test_app(
    engine: AsyncEngine, services_http: httpx.AsyncClient, clock: list[datetime]
) -> FastAPI:
    tokens = ServiceTokenProvider(
        "http://identity:8000", "observability", "observability-secret", services_http
    )
    auth = Auth(
        TokenVerifier("http://identity:8000/internal/v1/jwks", services_http),
        ModuleManifest.load(ROOT / "module.yaml"),
        EntitlementClient("http://licensing:8000", tokens, services_http),
    )
    return create_app(
        Container(
            engine=engine,
            auth=auth,
            cursors=CursorCodec("observability-secret", "observability.cursor.v1"),
            clock=lambda: clock[0],
        )
    )


@pytest.fixture(scope="session")
def database_admin_url() -> str:
    url = os.environ.get("AGENTOS_TEST_DATABASE_URL")
    if not url:
        pytest.skip("AGENTOS_TEST_DATABASE_URL is not set")
    return url


@pytest.fixture(scope="session")
def migrated_database(database_admin_url: str) -> Iterator[str]:
    """A throwaway database migrated with Alembic once per test session."""
    from alembic import command
    from alembic.config import Config

    name = f"observability_test_{uuid.uuid4().hex[:10]}"
    admin = create_engine(database_admin_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    url = make_url(database_admin_url).set(database=name)
    config = Config(str(ROOT / "alembic.ini"))
    config.attributes["url"] = url
    command.upgrade(config, "head")
    yield url.render_as_string(hide_password=False)
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
    admin.dispose()


@pytest.fixture
async def engine(migrated_database: str) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(migrated_database)
    async with engine.begin() as conn:
        tables = ", ".join(f'"{table.name}"' for table in metadata.sorted_tables)
        await conn.execute(text(f"TRUNCATE {tables}"))
    yield engine
    await engine.dispose()


@pytest.fixture
async def api(
    engine: AsyncEngine, services_http: httpx.AsyncClient, clock: list[datetime]
) -> AsyncIterator[httpx.AsyncClient]:
    app = build_test_app(engine, services_http, clock)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://observability"
    ) as client:
        yield client


def _wait_for_port(port: int, timeout: float = 15.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with socket.socket() as sock:
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.2)
    raise TimeoutError(f"port {port} did not open")


@pytest.fixture
def nats_server(tmp_path: Path) -> Iterator[Callable[[str], str]]:
    """Throwaway nats-server (JetStream) on a random host port; skipped without Docker."""
    if shutil.which("docker") is None:
        pytest.skip("docker is required for broker integration tests")
    started: list[str] = []

    def start(config: str) -> str:
        path = tmp_path / "nats.json"
        path.write_text(config)
        path.chmod(0o644)
        container = subprocess.check_output(
            [
                "docker", "run", "-d", "--rm", "-p", "127.0.0.1::4222",
                "-v", f"{path}:/etc/nats/nats.json:ro", NATS_IMAGE, "-c", "/etc/nats/nats.json",
            ],
            text=True,
        ).strip()  # fmt: skip
        started.append(container)
        mapping = subprocess.check_output(["docker", "port", container, "4222/tcp"], text=True)
        port = int(mapping.splitlines()[0].rsplit(":", 1)[1])
        _wait_for_port(port)
        return f"nats://127.0.0.1:{port}"

    yield start
    for container in started:
        subprocess.run(["docker", "rm", "-f", container], capture_output=True, check=False)
