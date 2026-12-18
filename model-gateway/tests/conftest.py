import json
import time
import uuid
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from jwt.algorithms import OKPAlgorithm

from agentos_model_gateway.config import Settings
from agentos_model_gateway.main import create_app

KID = "test-key-1"
TENANT = "0b7d1c3e-5a40-4c5e-9a43-1f0a7c2e9b01"
OTHER_TENANT = "6c2f8a10-3d4b-4e5f-8a9b-0c1d2e3f4a5b"
MANIFEST = Path(__file__).resolve().parents[1] / "module.yaml"
Handler = Callable[[httpx.Request], httpx.Response]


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
            "sub": "a1000000-0000-4000-8000-000000000002",
            "tid": TENANT,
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
    """Identity (JWKS, service tokens), licensing and provider hosts behind one MockTransport."""

    def __init__(self, jwks: dict[str, Any], service_token: Callable[[str], str]) -> None:
        self.jwks = jwks
        self.service_token = service_token
        self.identity_up = True
        self.licensing_status: int = 200
        self.entitlements: dict[str, str] = {}
        self.providers: dict[str, Handler] = {}
        self.provider_requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        host, path = request.url.host, request.url.path
        if host == "identity.test":
            if not self.identity_up:
                return httpx.Response(503)
            if path == "/internal/v1/jwks":
                return httpx.Response(200, json=self.jwks)
            if path == "/internal/v1/service-tokens":
                service_id = json.loads(request.content)["service_id"]
                token = self.service_token(service_id)
                return httpx.Response(200, json={"access_token": token, "expires_in": 300})
        if host == "licensing.test":
            if self.licensing_status != 200:
                return httpx.Response(self.licensing_status)
            tenant = path.split("/")[-2]
            return httpx.Response(200, json={"status": self.entitlements.get(tenant, "active")})
        if host in self.providers:
            self.provider_requests.append(request)
            return self.providers[host](request)
        return httpx.Response(404)


@pytest.fixture
def core(jwks: dict[str, Any], service_token: Callable[[str], str]) -> FakeCore:
    return FakeCore(jwks, service_token)


def make_settings(secrets_dir: Path, live: tuple[str, ...] = ()) -> Settings:
    return Settings(
        env="test",
        secrets_dir=secrets_dir,
        identity_url="http://identity.test",
        licensing_url="http://licensing.test",
        log_level="INFO",
        manifest_path=MANIFEST,
        live_providers=live,
        provider_keys_dir=secrets_dir,
        openai_base_url="https://openai.test/v1",
        anthropic_base_url="https://anthropic.test",
        openai_models=None,
        anthropic_models=None,
    )


@pytest.fixture
def secrets_dir(tmp_path: Path) -> Path:
    (tmp_path / "service_secret").write_text("synthetic-service-secret\n")
    (tmp_path / "openai_api_key").write_text("sk-synthetic-openai\n")
    (tmp_path / "anthropic_api_key").write_text("sk-ant-synthetic\n")
    return tmp_path


@pytest.fixture
def make_client(core: FakeCore, secrets_dir: Path) -> Callable[..., httpx.AsyncClient]:
    def _make(live: tuple[str, ...] = ()) -> httpx.AsyncClient:
        upstream = httpx.AsyncClient(transport=httpx.MockTransport(core))
        app = create_app(make_settings(secrets_dir, live), http=upstream)
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://mg")

    return _make


@pytest.fixture
async def client(make_client: Callable[..., httpx.AsyncClient]) -> AsyncIterator[httpx.AsyncClient]:
    async with make_client() as http:
        yield http
