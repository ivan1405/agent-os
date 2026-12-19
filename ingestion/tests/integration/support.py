"""Identity and licensing stand-ins at the HTTP boundary, token minting and import helpers."""

import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
import jwt
from agentos_auth import (
    Auth,
    EntitlementClient,
    ModuleManifest,
    ServiceTokenProvider,
    TokenVerifier,
)
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from jwt.algorithms import OKPAlgorithm
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from agentos_ingestion.adapters import queries
from agentos_ingestion.application.importer import Importer
from agentos_ingestion.config import Limits, RootConfig
from agentos_ingestion.workers.worker import Worker

NORTHWIND = UUID("0b7d1c3e-5a40-4c5e-9a43-1f0a7c2e9b01")
CONTOSO = UUID("6f2e8a91-3c4b-4d7e-8f10-2a9b5c6d7e02")
ADA = "a1000000-0000-4000-8000-000000000001"  # northwind admin
GRACE = "a1000000-0000-4000-8000-000000000002"  # northwind builder
ALAN = "a1000000-0000-4000-8000-000000000003"  # northwind viewer
MAYA = "b2000000-0000-4000-8000-000000000001"  # contoso admin
MODULE = Path(__file__).resolve().parents[2]
KID = "ingestion-test-key"
SENTINELS = (
    "SYNTHETIC-PROMPT-ALPHA",
    "SYNTHETIC-OUTPUT-BRAVO",
    "SYNTHETIC-TOOLARG-CHARLIE",
    "sk-synthetic-DELTA-000",
    "SYNTHETIC-SUMMARY-ECHO",
    "/workspace/synthetic-user",
    "workspace-synthetic-user",
)


@dataclass
class Platform:
    """Answers identity JWKS / service-token calls and licensing entitlement lookups."""

    key: Ed25519PrivateKey = field(default_factory=Ed25519PrivateKey.generate)
    entitlements: dict[UUID, str] = field(
        default_factory=lambda: {NORTHWIND: "active", CONTOSO: "active"}
    )
    licensing_down: bool = False
    entitlement_calls: int = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.url.host == "identity" and path == "/internal/v1/jwks":
            jwk = OKPAlgorithm.to_jwk(self.key.public_key(), as_dict=True)
            return httpx.Response(
                200, json={"keys": [{**jwk, "kid": KID, "alg": "EdDSA", "use": "sig"}]}
            )
        if request.url.host == "identity" and path == "/internal/v1/service-tokens":
            return httpx.Response(
                200, json={"access_token": self.service("ingestion"), "expires_in": 900}
            )
        if request.url.host == "licensing" and path.startswith("/internal/v1/entitlements/"):
            self.entitlement_calls += 1
            if self.licensing_down:
                return httpx.Response(503, json={"error": {"code": "dependency_unavailable"}})
            tenant, entitlement = path.rsplit("/", 2)[-2:]
            status = (
                self.entitlements.get(UUID(tenant), "none")
                if entitlement == "ingestion"
                else "none"
            )
            return httpx.Response(200, json={"status": status})
        return httpx.Response(404)

    def http(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self.handler))

    def _sign(self, claims: dict[str, Any]) -> str:
        now = int(time.time())
        base = {
            "iss": "agentos-identity",
            "aud": "agentos",
            "iat": now,
            "exp": now + 900,
            "jti": str(uuid.uuid4()),
        }
        return jwt.encode({**base, **claims}, self.key, algorithm="EdDSA", headers={"kid": KID})

    def user(self, subject: str, tenant: UUID, role: str) -> dict[str, str]:
        token = self._sign(
            {
                "typ": "access",
                "sub": subject,
                "tid": str(tenant),
                "role": role,
                "sid": str(uuid.uuid4()),
            }
        )
        return {"Authorization": f"Bearer {token}"}

    def service(self, service_id: str) -> str:
        return self._sign({"typ": "service", "sub": f"service:{service_id}"})

    def auth(self, http: httpx.AsyncClient) -> Auth:
        return Auth(
            TokenVerifier("http://identity/internal/v1/jwks", http),
            ModuleManifest.load(MODULE / "module.yaml"),
            EntitlementClient(
                "http://licensing",
                ServiceTokenProvider("http://identity", "ingestion", "s" * 32, http),
                http,
            ),
        )


async def queue(
    engine: AsyncEngine, tenant: UUID, source_id: UUID, mode: str = "incremental"
) -> UUID:
    async with engine.begin() as conn:
        run = await queries.create_run(conn, tenant, source_id, mode, requested_by=ADA)
    return UUID(str(run.id))


async def run_import(
    worker: Worker, engine: AsyncEngine, tenant: UUID, source_id: UUID, mode: str = "incremental"
) -> dict[str, Any]:
    run_id = await queue(engine, tenant, source_id, mode)
    assert await worker.run_once() == run_id
    async with engine.connect() as conn:
        row = await queries.get_run(conn, tenant, run_id)
    assert row is not None
    return queries.run_view(row)


class AllowAll:
    async def require(self, tenant_id: UUID, entitlement: str) -> None:
        return None


def make_worker(
    engine: AsyncEngine,
    roots: dict[str, RootConfig],
    limits: Limits | None = None,
    entitlements: Any = None,
    clock: Callable[[], float] = time.time,
    sources_for: tuple[RootConfig, ...] = (),
) -> Worker:
    importer = Importer(
        engine, roots, limits or Limits(settle_seconds=0), clock=clock, home="/nonexistent-home"
    )
    return Worker(
        engine,
        importer,
        entitlements or AllowAll(),
        poll_seconds=0.05,
        roots=sources_for,
    )


async def scalar(engine: AsyncEngine, sql: str, **params: Any) -> Any:
    async with engine.connect() as conn:
        return (await conn.execute(text(sql), params)).scalar_one()


async def dump_tables(engine: AsyncEngine) -> str:
    """Every stored row except file checkpoints (which hold root-relative names) as text."""
    tables = [
        "sources",
        "import_runs",
        "sessions",
        "records",
        "usage_records",
        "projects",
        "quarantine",
        "event_outbox",
    ]
    parts = []
    async with engine.connect() as conn:
        for table in tables:
            rows = (
                await conn.execute(text(f"SELECT row_to_json(t)::text FROM {table} t"))  # noqa: S608 - fixed table names
            ).scalars()
            parts.extend(rows)
    return "\n".join(parts)
