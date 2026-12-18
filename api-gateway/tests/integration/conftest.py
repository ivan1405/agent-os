import asyncio
import socket
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import jwt
import pytest
import uvicorn
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import FastAPI, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse

from agentos_api_gateway.catalog import Catalog
from agentos_api_gateway.config import Settings
from agentos_api_gateway.main import assemble, build_app, readiness_checks
from agentos_api_gateway.proxy import internal_client, upstream_client
from tests.conftest import Mint

GATEWAY_SECRET = "synthetic-gateway-secret"
FRONTEND_PAGE = "<!doctype html><title>Agent OS</title>"
METHODS = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"]


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def module_app(
    name: str, release: asyncio.Event, extra: Callable[[FastAPI], None] | None = None
) -> FastAPI:
    """A stand-in module: health, one SSE stream and an echo of everything it receives."""
    app = FastAPI()

    @app.get("/health/live")
    @app.get("/health/ready")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get(f"/api/v1/{name}/stream")
    async def stream() -> StreamingResponse:
        async def events() -> AsyncIterator[bytes]:
            yield b"data: one\n\n"
            await release.wait()
            yield b"data: two\n\n"

        return StreamingResponse(events(), media_type="text/event-stream")

    if extra is not None:
        extra(app)

    @app.api_route("/{path:path}", methods=METHODS)
    async def echo(request: Request) -> JSONResponse:
        body = await request.body()
        return JSONResponse(
            {
                "module": name,
                "method": request.method,
                "path": request.url.path,
                "query": request.url.query,
                "headers": dict(request.headers),
                "body_bytes": len(body),
            }
        )

    return app


def identity_routes(jwks: dict[str, Any], mint: Mint) -> Callable[[FastAPI], None]:
    def add(app: FastAPI) -> None:
        @app.get("/internal/v1/jwks")
        async def keys() -> dict[str, Any]:
            return jwks

        @app.post("/internal/v1/service-tokens")
        async def service_token(body: dict[str, str]) -> Response:
            if body.get("secret") != GATEWAY_SECRET:
                return JSONResponse({"error": {"code": "unauthenticated"}}, status_code=401)
            token = mint(service=body["service_id"])
            return JSONResponse({"access_token": token, "token_type": "Bearer", "expires_in": 300})

        @app.get("/api/v1/auth/moved")
        async def moved(request: Request) -> Response:
            return RedirectResponse(f"{request.base_url}api/v1/auth/cookies?next=1")

        @app.get("/api/v1/auth/elsewhere")
        async def elsewhere() -> Response:
            return RedirectResponse("https://login.example/api/v1/auth/cookies")

        @app.get("/api/v1/auth/cookies")
        async def cookies() -> Response:
            response = Response(b"ok", media_type="text/plain")
            response.raw_headers.append((b"set-cookie", b"agentos_at=a; HttpOnly; Path=/"))
            response.raw_headers.append(
                (b"set-cookie", b"agentos_rt=r; HttpOnly; Path=/api/v1/auth")
            )
            return response

    return add


@dataclass
class FakeLicensing:
    """Answers entitlement decisions as contracts/auth/README.md specifies."""

    public_key: Any
    grants: dict[tuple[str, str], str] = field(default_factory=dict)
    callers: list[str] = field(default_factory=list)

    def _caller(self, request: Request) -> str | None:
        token = request.headers.get("authorization", "").removeprefix("Bearer ")
        try:
            claims = jwt.decode(token, self.public_key, algorithms=["EdDSA"], audience="agentos")
        except jwt.PyJWTError:
            return None
        return str(claims["sub"])

    def app(self) -> FastAPI:
        app = FastAPI()

        @app.get("/health/live")
        @app.get("/health/ready")
        async def health() -> dict[str, str]:
            return {"status": "ok"}

        @app.get("/internal/v1/entitlements/{tenant_id}/{entitlement}")
        async def decision(tenant_id: str, entitlement: str, request: Request) -> Response:
            caller = self._caller(request)
            if caller is None:
                return JSONResponse({"error": {"code": "unauthenticated"}}, status_code=401)
            self.callers.append(caller)
            status = self.grants.get((tenant_id, entitlement), "none")
            return JSONResponse({"status": status, "valid_until": None, "limits": {}})

        @app.get("/internal/v1/entitlements/{tenant_id}")
        async def decisions(tenant_id: str, request: Request) -> Response:
            caller = self._caller(request)
            if caller is None:
                return JSONResponse({"error": {"code": "unauthenticated"}}, status_code=401)
            self.callers.append(caller)
            entitlements = {
                name: {"status": status, "valid_until": None, "limits": {}}
                for (tenant, name), status in self.grants.items()
                if tenant == tenant_id
            }
            return JSONResponse({"tenant_id": tenant_id, "entitlements": entitlements})

        return app


def frontend_app() -> FastAPI:
    app = FastAPI()

    @app.get("/{path:path}")
    async def page() -> HTMLResponse:
        return HTMLResponse(FRONTEND_PAGE)

    return app


def entry(
    module_id: str,
    port: int,
    routes: list[dict[str, Any]],
    actions: list[dict[str, Any]] | None = None,
    entitlement: str | None = None,
) -> dict[str, Any]:
    return {
        "id": module_id,
        "kind": "optional" if entitlement else "core",
        "entitlement": entitlement,
        "service": {"host": "127.0.0.1", "port": port, "health": "/health/ready"},
        "routes": routes,
        "actions": actions or [],
    }


def action(action_id: str, min_role: str, licensed: bool = False) -> dict[str, Any]:
    return {
        "id": action_id,
        "description": "Synthetic.",
        "min_role": min_role,
        "licensed": licensed,
    }


@dataclass
class Stack:
    url: str
    ports: dict[str, int]
    apps: dict[str, FastAPI]
    licensing: FakeLicensing
    release: asyncio.Event
    running: dict[str, tuple[uvicorn.Server, "asyncio.Task[None]"]] = field(default_factory=dict)

    async def start(self, name: str) -> None:
        config = uvicorn.Config(
            self.apps[name],
            host="127.0.0.1",
            port=self.ports[name],
            log_level="warning",
            access_log=False,
            lifespan="off",
            timeout_graceful_shutdown=1,
        )
        server = uvicorn.Server(config)
        task = asyncio.create_task(server.serve())
        while not server.started:
            if task.done():
                task.result()
                raise RuntimeError(f"{name} did not start")
            await asyncio.sleep(0.01)
        self.running[name] = (server, task)

    async def stop(self, name: str) -> None:
        server, task = self.running.pop(name)
        server.should_exit = True
        await task

    async def close(self) -> None:
        for name in list(self.running):
            await self.stop(name)


@pytest.fixture
async def stack(
    tmp_path: Path, jwks: dict[str, Any], mint: Mint, signing_key: Ed25519PrivateKey
) -> AsyncIterator[Stack]:
    names = ["gateway", "identity", "licensing", "registry", "finops", "distribution", "frontend"]
    ports = {name: free_port() for name in names}
    release = asyncio.Event()
    licensing = FakeLicensing(signing_key.public_key())
    apps = {
        "identity": module_app("identity", release, identity_routes(jwks, mint)),
        "licensing": licensing.app(),
        "registry": module_app("registry", release),
        "finops": module_app("finops", release),
        "distribution": module_app("distribution", release),
        "frontend": frontend_app(),
    }
    catalog = Catalog.from_dict(
        {
            "modules": [
                entry("api-gateway", ports["gateway"], []),
                entry(
                    "identity",
                    ports["identity"],
                    [{"prefix": "/api/v1/auth", "public": True}, {"prefix": "/api/v1/me"}],
                    [action("identity.members.read", "admin")],
                ),
                entry(
                    "licensing",
                    ports["licensing"],
                    [{"prefix": "/api/v1/licensing"}],
                    [action("licensing.tenant.read", "admin")],
                ),
                entry(
                    "registry",
                    ports["registry"],
                    [{"prefix": "/api/v1/registry"}],
                    [
                        action("registry.agent.read", "viewer"),
                        action("registry.agent.write", "builder"),
                    ],
                ),
                entry(
                    "finops",
                    ports["finops"],
                    [{"prefix": "/api/v1/finops"}],
                    [action("finops.costs.read", "viewer", licensed=True)],
                    entitlement="finops",
                ),
            ]
        }
    )
    (tmp_path / "service_secret").write_text(GATEWAY_SECRET)
    settings = Settings(
        env="test",
        secrets_dir=tmp_path,
        identity_url=f"http://127.0.0.1:{ports['identity']}",
        licensing_url=f"http://127.0.0.1:{ports['licensing']}",
        frontend_url=f"http://127.0.0.1:{ports['frontend']}",
        distribution_url=f"http://127.0.0.1:{ports['distribution']}",
        max_body_bytes=1024,
        readiness_ttl_seconds=0.0,
        read_timeout_seconds=5.0,
    )
    internal = internal_client()
    upstream = upstream_client()
    gateway, capabilities = assemble(settings, catalog, internal, upstream)
    apps["gateway"] = build_app(gateway, capabilities, readiness_checks(settings, internal))
    running = Stack(f"http://127.0.0.1:{ports['gateway']}", ports, apps, licensing, release)
    try:
        for name in ("identity", "licensing", "registry", "distribution", "frontend", "gateway"):
            await running.start(name)
        yield running
    finally:
        release.set()
        await running.close()
        await internal.aclose()
        await upstream.aclose()


@pytest.fixture
async def client(stack: Stack) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(base_url=stack.url, timeout=10) as http:
        yield http
