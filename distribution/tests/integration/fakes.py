"""Fake identity, licensing, registry, governance and runtime, shaped like the internal contracts
distribution relies on (identity and licensing from contracts/auth, the rest as proposed in the
README's contract requests). They run as a real HTTP server so distribution's adapters are tested.
"""

import hashlib
import socket
import threading
import time
from typing import Any
from uuid import UUID, uuid4

import jwt
import uvicorn
from fastapi import FastAPI, Header, HTTPException, Request

from tests.tokens import TokenMinter

SERVICE_SECRET = "synthetic-service-secret"
Key = tuple[UUID, UUID, int]


class Siblings:
    def __init__(self, tokens: TokenMinter) -> None:
        self.tokens = tokens
        self.url = ""
        self.versions: dict[Key, dict[str, Any]] = {}
        self.decisions: dict[tuple[UUID, UUID, int, str], str] = {}
        self.decision_requests: list[dict[str, Any]] = []
        self.no_rule: set[UUID] = set()
        self.core_down: set[UUID] = set()
        self.governance_down: set[UUID] = set()
        self.unlicensed: set[UUID] = set()
        self.outputs: dict[Key, Any] = {}
        self.runs: dict[tuple[UUID, str], dict[str, Any]] = {}
        self.run_requests: list[dict[str, Any]] = []

    def publish_version(
        self,
        tenant_id: UUID,
        input_schema: dict[str, Any],
        *,
        name: str = "Synthetic agent",
        version: int = 1,
        status: str = "published",
        agent_id: UUID | None = None,
    ) -> UUID:
        agent = agent_id or uuid4()
        self.versions[(tenant_id, agent, version)] = {
            "agent_id": str(agent),
            "version": version,
            "name": name,
            "description": "Synthetic test agent",
            "digest": "sha256:" + hashlib.sha256(f"{agent}:{version}".encode()).hexdigest(),
            "status": status,
            "input_schema": input_schema,
        }
        return agent

    def requests_for(self, tenant_id: UUID) -> list[dict[str, Any]]:
        return [item for item in self.run_requests if item["tenant_id"] == str(tenant_id)]

    def decisions_for(self, tenant_id: UUID) -> list[dict[str, Any]]:
        return [item for item in self.decision_requests if item["tenant_id"] == str(tenant_id)]

    def _decide(self, body: dict[str, Any]) -> tuple[bool, str]:
        """Governance's order: an approval for the scope or `general`, then the exact digest."""
        key = (UUID(body["tenant_id"]), UUID(body["agent_id"]), int(body["agent_version"]))
        statuses = [self.decisions.get((*key, scope)) for scope in (body["scope"], "general")]
        if "approved" in statuses:
            version = self.versions.get(key)
            if version is not None and body.get("digest") not in (None, version["digest"]):
                return False, "digest_mismatch"
            return True, "approved"
        latest = next((status for status in statuses if status), None)
        return False, f"approval_{latest}" if latest else "approval_missing"

    def _service(self, authorization: str | None) -> str:
        scheme, _, token = (authorization or "").partition(" ")
        try:
            claims = self.tokens.subject(token) if scheme == "Bearer" else {}
        except jwt.PyJWTError:
            claims = {}
        if claims.get("typ") != "service":
            raise HTTPException(401)
        return str(claims["sub"])

    def app(self) -> FastAPI:
        app = FastAPI()

        @app.get("/internal/v1/jwks")
        async def jwks() -> dict[str, Any]:
            return self.tokens.jwks()

        @app.post("/internal/v1/service-tokens")
        async def service_token(body: dict[str, str]) -> dict[str, Any]:
            if body.get("secret") != SERVICE_SECRET:
                raise HTTPException(401)
            return {
                "access_token": self.tokens.service(body["service_id"]),
                "token_type": "Bearer",
                "expires_in": 900,
            }

        @app.get("/internal/v1/entitlements/{tenant_id}/{entitlement}")
        async def entitlement(
            tenant_id: UUID, entitlement: str, authorization: str | None = Header(None)
        ) -> dict[str, str]:
            self._service(authorization)
            active = entitlement == "distribution" and tenant_id not in self.unlicensed
            return {"status": "active" if active else "none"}

        @app.get("/internal/v1/tenants/{tenant_id}/agents/{agent_id}/versions/{version}")
        async def agent_version(
            tenant_id: UUID, agent_id: UUID, version: int, authorization: str | None = Header(None)
        ) -> dict[str, Any]:
            self._service(authorization)
            found = self.versions.get((tenant_id, agent_id, version))
            if found is None:
                raise HTTPException(404)
            return found

        @app.get("/internal/v1/tenants/{tenant_id}/approval-requirements")
        async def approval_requirements(
            tenant_id: UUID, authorization: str | None = Header(None)
        ) -> dict[str, Any]:
            self._service(authorization)
            if tenant_id in self.core_down:
                raise HTTPException(503)
            actions = [] if tenant_id in self.no_rule else ["agent.distribute"]
            return {"tenant_id": str(tenant_id), "required_actions": actions}

        @app.post("/internal/v1/decisions")
        async def decide(request: Request, authorization: str | None = Header(None)) -> Any:
            caller = self._service(authorization)
            body = await request.json()
            self.decision_requests.append({"caller": caller, **body})
            if UUID(body["tenant_id"]) in self.governance_down:
                raise HTTPException(503)
            allowed, reason = self._decide(body)
            return {
                "allowed": allowed,
                "required": True,
                "reason": reason,
                "approval_id": None,
                "policy_id": None,
                "policy_revision": None,
                "checked_at": "2026-12-18T19:30:00Z",
            }

        @app.post("/internal/v1/tenants/{tenant_id}/runs")
        async def start_run(
            tenant_id: UUID,
            request: Request,
            authorization: str | None = Header(None),
            idempotency_key: str | None = Header(None),
        ) -> dict[str, Any]:
            caller = self._service(authorization)
            body = await request.json()
            key = (tenant_id, UUID(body["agent_id"]), int(body["agent_version"]))
            version = self.versions.get(key)
            if version is None:
                raise HTTPException(404)
            if version["digest"] != body["digest"]:
                raise HTTPException(409)
            self.run_requests.append(
                {
                    "tenant_id": str(tenant_id),
                    "caller": caller,
                    "idempotency_key": idempotency_key,
                    **body,
                }
            )
            run_id = f"run_{uuid4().hex}"
            run = {
                "run_id": run_id,
                "agent_id": body["agent_id"],
                "agent_version": key[2],
                "status": "succeeded",
                "output": self.outputs.get(key, {"answer": f"handled {len(body['input'])} fields"}),
                "error_code": None,
            }
            self.runs[(tenant_id, run_id)] = run
            return run

        @app.get("/internal/v1/tenants/{tenant_id}/runs/{run_id}")
        async def get_run(
            tenant_id: UUID, run_id: str, authorization: str | None = Header(None)
        ) -> dict[str, Any]:
            self._service(authorization)
            run = self.runs.get((tenant_id, run_id))
            if run is None:
                raise HTTPException(404)
            return run

        return app


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
        return port


class ServerThread:
    """Runs an ASGI app in uvicorn on its own thread and event loop."""

    def __init__(self, app: Any, port: int) -> None:
        config = uvicorn.Config(
            app, host="127.0.0.1", port=port, log_config=None, log_level="warning", lifespan="on"
        )
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(target=self.server.run, daemon=True)

    def __enter__(self) -> "ServerThread":
        self.thread.start()
        deadline = time.monotonic() + 30
        while not self.server.started:
            if not self.thread.is_alive() or time.monotonic() > deadline:
                raise RuntimeError("test server did not start")
            time.sleep(0.05)
        return self

    def __exit__(self, *_: object) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=15)
