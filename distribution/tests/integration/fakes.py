"""Fake identity, licensing, registry, governance and runtime, run as a real HTTP server so
distribution's adapters are tested. Registry and runtime follow their OpenAPI contracts: every
payload the fakes accept or answer is checked against `contracts/http/<module>/v1/openapi.yaml`
when that file is present (runtime's lands with workstream E).
"""

import hashlib
import socket
import threading
import time
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import jwt
import uvicorn
import yaml
from fastapi import FastAPI, Header, HTTPException, Request
from jsonschema import Draft202012Validator

from tests.tokens import TokenMinter

SERVICE_SECRET = "synthetic-service-secret"
REPO_ROOT = Path(__file__).resolve().parents[3]
NOW = "2026-12-18T19:00:00Z"
RUN_CREATE_FIELDS = {"tenant_id", "on_behalf_of", "agent_id", "agent_version", "input"}
Key = tuple[UUID, UUID, int]


class Contract:
    def __init__(self, module: str) -> None:
        path = REPO_ROOT / "contracts" / "http" / module / "v1" / "openapi.yaml"
        self.components = yaml.safe_load(path.read_text())["components"] if path.exists() else None

    def errors(self, schema: str, payload: Any) -> list[str]:
        if self.components is None:
            return []
        document = {"$ref": f"#/components/schemas/{schema}", "components": self.components}
        return [error.message for error in Draft202012Validator(document).iter_errors(payload)]

    def answer(self, schema: str, payload: dict[str, Any]) -> dict[str, Any]:
        problems = self.errors(schema, payload)
        assert not problems, f"fake {schema} breaks the contract: {problems[:3]}"
        return payload


REGISTRY = Contract("registry")
RUNTIME = Contract("runtime")


class Siblings:
    def __init__(self, tokens: TokenMinter) -> None:
        self.tokens = tokens
        self.url = ""
        self.agents: dict[tuple[UUID, UUID], dict[str, Any]] = {}
        self.versions: dict[Key, dict[str, Any]] = {}
        self.launch_denials: dict[tuple[UUID, UUID], str] = {}
        self.access_checks: list[dict[str, Any]] = []
        self.decisions: dict[tuple[UUID, UUID, int, str], str] = {}
        self.decision_requests: list[dict[str, Any]] = []
        self.no_rule: set[UUID] = set()
        self.core_down: set[UUID] = set()
        self.governance_down: set[UUID] = set()
        self.unlicensed: set[UUID] = set()
        self.outputs: dict[Key, Any] = {}
        self.pending: set[tuple[UUID, UUID]] = set()
        self.runs: dict[tuple[UUID, str], dict[str, Any]] = {}
        self.run_requests: list[dict[str, Any]] = []

    def publish_version(
        self,
        tenant_id: UUID,
        input_schema: dict[str, Any] | None,
        *,
        name: str = "Synthetic agent",
        version: int = 1,
        status: str = "published",
        agent_id: UUID | None = None,
    ) -> UUID:
        agent = agent_id or uuid4()
        owner = str(uuid4())
        self.versions[(tenant_id, agent, version)] = {
            "agent_id": str(agent),
            "version": version,
            "status": status,
            "digest": "sha256:" + hashlib.sha256(f"{agent}:{version}".encode()).hexdigest(),
            "source": "studio",
            "published_by": owner,
            "published_at": NOW,
            "withdrawn_at": NOW if status == "withdrawn" else None,
            "tenant_id": str(tenant_id),
            "kind": "native",
            "snapshot": {
                "model": {"provider": "local", "name": "synthetic-model"},
                "tools": [],
                "input_schema": input_schema,
                "pricing_ref": None,
                "endpoint": None,
                "capabilities": [],
                "has_instructions": True,
                "instructions": "Synthetic private instructions.",
            },
        }
        self.agents.setdefault(
            (tenant_id, agent),
            {
                "id": str(agent),
                "tenant_id": str(tenant_id),
                "kind": "native",
                "name": name,
                "description": "Synthetic test agent",
                "owner_id": owner,
                "team": None,
                "tags": [],
                "capabilities": [],
                "provider": None,
                "protocol": None,
                "endpoint_url": None,
                "visibility": "tenant",
                "lifecycle": "active",
                "provenance": {
                    "source": "studio",
                    "registered_by": owner,
                    "import_id": None,
                    "card_digest": None,
                    "untrusted_fields": [],
                },
                "execution": {"mode": "hosted", "endpoint_verified": False},
                "latest_version": version,
                "revision": 1,
                "created_at": NOW,
                "updated_at": NOW,
            },
        )
        return agent

    def requests_for(self, tenant_id: UUID) -> list[dict[str, Any]]:
        return [item for item in self.run_requests if item["tenant_id"] == str(tenant_id)]

    def checks_for(self, tenant_id: UUID) -> list[dict[str, Any]]:
        return [item for item in self.access_checks if item["tenant_id"] == str(tenant_id)]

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

    def _access(self, body: dict[str, Any]) -> dict[str, Any]:
        """Registry's launch rule: visible agent, exact version, `published`."""
        tenant, agent = UUID(body["tenant_id"]), UUID(body["agent_id"])
        version = body.get("version")
        found = self.versions.get((tenant, agent, version)) if version else None
        if (tenant, agent) not in self.agents:
            reason = "not_found"
        elif (tenant, agent) in self.launch_denials:
            reason = self.launch_denials[(tenant, agent)]
        elif found is None:
            reason = "version_not_found"
        elif found["status"] != "published":
            reason = "version_withdrawn"
        else:
            reason = "allowed"
        return {
            "decision": "allow" if reason == "allowed" else "deny",
            "reason": reason,
            "agent_id": body["agent_id"],
            "version": version,
            "version_status": found["status"] if found else None,
            "digest": found["digest"] if found else None,
            "kind": "native" if found else None,
        }

    def _run(self, tenant_id: UUID, run_id: str) -> dict[str, Any]:
        state = self.runs[(tenant_id, run_id)]
        _, agent, version = key = state["key"]
        done = state["polls"] > 0 and (tenant_id, agent) not in self.pending
        status = "succeeded" if done else "running" if state["polls"] else "queued"
        fallback = {"text": f"handled {len(state['input'])} fields"}
        return RUNTIME.answer(
            "Run",
            {
                "id": run_id,
                "agent_id": str(agent),
                "agent_version": version,
                "status": status,
                "mode": "mcp",
                "execution": {
                    "digest": state["digest"],
                    "provider": "local",
                    "model": "synthetic-model",
                    "simulated": True,
                    "rate_version": None,
                },
                "created_by": state["user_id"],
                "created_at": NOW,
                "started_at": None if status == "queued" else NOW,
                "finished_at": NOW if done else None,
                "latency_ms": 5 if done else None,
                "error_code": None,
                "input": state["input"],
                "output": self.outputs.get(key, fallback) if done else None,
                "error": None,
                "usage": {
                    "tokens": {
                        "input_uncached": None,
                        "cache_read": None,
                        "cache_write": None,
                        "output": None,
                    },
                    "pricing_status": "unpriced",
                    "currency": "USD",
                    "estimated_cost": None,
                    "usage_ids": [],
                },
                "steps": [],
                "tool_call_count": 0,
                "deadline_at": NOW,
                "cancel_requested": False,
            },
        )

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

        @app.get("/internal/v1/agents/{agent_id}")
        async def internal_agent(
            agent_id: UUID, tenant_id: UUID, authorization: str | None = Header(None)
        ) -> dict[str, Any]:
            self._service(authorization)
            agent = self.agents.get((tenant_id, agent_id))
            if agent is None:
                raise HTTPException(404)
            versions = sorted(
                (item for key, item in self.versions.items() if key[:2] == (tenant_id, agent_id)),
                key=lambda item: -int(item["version"]),
            )
            private = {"tenant_id", "kind", "snapshot"}
            summaries = [{k: v for k, v in item.items() if k not in private} for item in versions]
            return REGISTRY.answer("InternalAgent", {**agent, "grants": [], "versions": summaries})

        @app.get("/internal/v1/agents/{agent_id}/versions/{version}")
        async def internal_version(
            agent_id: UUID, version: int, tenant_id: UUID, authorization: str | None = Header(None)
        ) -> dict[str, Any]:
            self._service(authorization)
            found = self.versions.get((tenant_id, agent_id, version))
            if found is None:
                raise HTTPException(404)
            return REGISTRY.answer("InternalVersion", found)

        @app.post("/internal/v1/access-checks")
        async def access_check(
            request: Request, authorization: str | None = Header(None)
        ) -> dict[str, Any]:
            caller = self._service(authorization)
            body = await request.json()
            problems = REGISTRY.errors("AccessCheckRequest", body)
            if problems:
                raise HTTPException(422, problems)
            self.access_checks.append({"caller": caller, **body})
            return REGISTRY.answer("AccessDecision", self._access(body))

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

        @app.post("/internal/v1/runs", status_code=202)
        async def create_run(
            request: Request,
            authorization: str | None = Header(None),
            idempotency_key: str | None = Header(None),
        ) -> dict[str, Any]:
            caller = self._service(authorization)
            body = await request.json()
            problems = RUNTIME.errors("InternalRunCreate", body)
            if set(body) != RUN_CREATE_FIELDS or set(body["on_behalf_of"]) != {"user_id", "role"}:
                problems.append(f"unexpected fields {sorted(body)}")
            if not idempotency_key:
                problems.append("Idempotency-Key is required")
            if problems:
                raise HTTPException(422, problems)
            tenant = UUID(body["tenant_id"])
            key = (tenant, UUID(body["agent_id"]), int(body["agent_version"]))
            version = self.versions.get(key)
            if version is None:
                raise HTTPException(404)
            self.run_requests.append({"caller": caller, "idempotency_key": idempotency_key, **body})
            run_id = f"run_{uuid4().hex}"
            self.runs[(tenant, run_id)] = {
                "key": key,
                "digest": version["digest"],
                "user_id": body["on_behalf_of"]["user_id"],
                "input": body["input"],
                "polls": 0,
            }
            return self._run(tenant, run_id)

        @app.get("/internal/v1/runs/{run_id}")
        async def get_run(
            run_id: str, tenant_id: UUID, authorization: str | None = Header(None)
        ) -> dict[str, Any]:
            self._service(authorization)
            if (tenant_id, run_id) not in self.runs:
                raise HTTPException(404)
            self.runs[(tenant_id, run_id)]["polls"] += 1
            return self._run(tenant_id, run_id)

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
