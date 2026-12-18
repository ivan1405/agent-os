import json
import os
import time
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from jwt.algorithms import OKPAlgorithm
from sqlalchemy import create_engine, make_url, text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.pool import NullPool

from agentos_runtime.config import PACKAGE_DIR, Settings

KID = "test-key-1"
TENANT = uuid.UUID("0b7d1c3e-5a40-4c5e-9a43-1f0a7c2e9b01")
OTHER_TENANT = uuid.UUID("6c2f8a10-3d4b-4e5f-8a9b-0c1d2e3f4a5b")
BUILDER = "a1000000-0000-4000-8000-000000000002"
VIEWER = "a1000000-0000-4000-8000-000000000003"
ADMIN = "a1000000-0000-4000-8000-000000000001"
MANIFEST = Path(__file__).resolve().parents[1] / "module.yaml"
CONTRACTS = Path(__file__).resolve().parents[2] / "contracts"


@pytest.fixture
def signing_key() -> Ed25519PrivateKey:
    return Ed25519PrivateKey.generate()


@pytest.fixture
def jwks(signing_key: Ed25519PrivateKey) -> dict[str, Any]:
    jwk = OKPAlgorithm.to_jwk(signing_key.public_key(), as_dict=True)
    return {"keys": [{**jwk, "kid": KID, "alg": "EdDSA", "use": "sig"}]}


@pytest.fixture
def mint(signing_key: Ed25519PrivateKey) -> Callable[..., str]:
    def _mint(**overrides: Any) -> str:
        now = int(time.time())
        claims: dict[str, Any] = {
            "iss": "agentos-identity",
            "aud": "agentos",
            "typ": "access",
            "sub": BUILDER,
            "tid": str(TENANT),
            "role": "builder",
            "op": False,
            "sid": str(uuid.uuid4()),
            "iat": now,
            "exp": now + 900,
            "jti": str(uuid.uuid4()),
        }
        claims.update(overrides)
        claims = {k: v for k, v in claims.items() if v is not ...}
        return jwt.encode(claims, signing_key, algorithm="EdDSA", headers={"kid": KID})

    return _mint


@pytest.fixture
def service_token(mint: Callable[..., str]) -> Callable[[str], str]:
    def _token(service_id: str) -> str:
        return mint(typ="service", sub=f"service:{service_id}", tid=..., role=..., sid=..., op=...)

    return _token


class FakeCore:
    """Identity (JWKS, service tokens) and licensing behind one MockTransport."""

    def __init__(self, jwks: dict[str, Any], service_token: Callable[[str], str]) -> None:
        self.jwks = jwks
        self.service_token = service_token
        self.licensing_status = 200
        self.entitlements: dict[tuple[str, str], str] = {}
        self.others: dict[str, Callable[[httpx.Request], httpx.Response]] = {}
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        host, path = request.url.host, request.url.path
        if host == "identity.test":
            if path == "/internal/v1/jwks":
                return httpx.Response(200, json=self.jwks)
            if path == "/internal/v1/service-tokens":
                service_id = json.loads(request.content)["service_id"]
                token = self.service_token(service_id)
                return httpx.Response(200, json={"access_token": token, "expires_in": 300})
        if host == "licensing.test":
            if self.licensing_status != 200:
                return httpx.Response(self.licensing_status)
            tenant, entitlement = path.split("/")[-2:]
            status = self.entitlements.get((tenant, entitlement), "active")
            return httpx.Response(200, json={"status": status})
        if host in self.others:
            self.requests.append(request)
            return self.others[host](request)
        return httpx.Response(404)


@pytest.fixture
def core(jwks: dict[str, Any], service_token: Callable[[str], str]) -> FakeCore:
    return FakeCore(jwks, service_token)


@pytest.fixture
def upstream(core: FakeCore) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(core))


@pytest.fixture
def secrets_dir(tmp_path: Path) -> Path:
    (tmp_path / "service_secret").write_text("synthetic-service-secret\n")
    return tmp_path


def make_settings(secrets_dir: Path, database_url: str | None = None) -> Settings:
    return Settings(
        env="test",
        secrets_dir=secrets_dir,
        identity_url="http://identity.test",
        licensing_url="http://licensing.test",
        registry_url="http://registry.test",
        governance_url="http://governance.test",
        model_gateway_url="http://model-gateway.test",
        nats_url="nats://127.0.0.1:1",
        database_url=database_url,
        database_host="unused",
        database_port=5432,
        database_name="runtime",
        database_user="runtime",
        log_level="INFO",
        manifest_path=MANIFEST,
        rate_card_path=PACKAGE_DIR / "data" / "rates.json",
        sse_poll_seconds=0.02,
        sse_keepalive_seconds=15.0,
    )


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    """A fresh, migrated database per test session on AGENTOS_TEST_DATABASE_URL."""
    base = os.environ.get("AGENTOS_TEST_DATABASE_URL")
    if not base:
        pytest.skip("AGENTOS_TEST_DATABASE_URL is not set")
    from agentos_runtime.migrate import upgrade

    name = f"runtime_test_{uuid.uuid4().hex[:12]}"
    admin = create_engine(base, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    url = make_url(base).set(database=name).render_as_string(hide_password=False)
    upgrade(url)
    yield url
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
    admin.dispose()


@pytest.fixture
async def engine(database_url: str) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(database_url, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "TRUNCATE runs, run_steps, usage_records, usage_sequences, event_outbox"
                " RESTART IDENTITY CASCADE"
            )
        )
    yield engine
    await engine.dispose()


@pytest.fixture
async def harness(
    engine: AsyncEngine,
    core: FakeCore,
    upstream: httpx.AsyncClient,
    secrets_dir: Path,
    mint: Callable[..., str],
    service_token: Callable[[str], str],
    database_url: str,
) -> AsyncIterator[Any]:
    from agentos_runtime.main import create_app, wire
    from tests.fakes import FakeGateway, FakeGovernance, FakeRegistry, FakeRequirements
    from tests.integration.harness import Harness

    registry, governance, gateway = FakeRegistry(), FakeGovernance(), FakeGateway()
    requirements = FakeRequirements()
    wiring = wire(
        make_settings(secrets_dir, database_url),
        http=upstream,
        engine=engine,
        registry=registry,
        requirements=requirements,
        governance=governance,
        gateway=gateway,
    )
    app = create_app(wiring=wiring)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://runtime"
    ) as client:
        yield Harness(
            client,
            engine,
            wiring,
            registry,
            requirements,
            governance,
            gateway,
            core,
            mint,
            service_token,
        )
