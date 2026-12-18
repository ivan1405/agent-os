"""In-memory stand-ins derived from contracts/http/registry/v1 (internal routes) and the
registry event schemas. Marketplace must not import registry code."""

import copy
import hashlib
import re
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import httpx
from agentos_messaging import EventEnvelope

LAUNCHABLE = {"active", "deprecated"}
SERVICE_TOKEN = "svc-marketplace-token"
REVIEWER = UUID("5f0c2a8e-3b7d-4c1e-9a64-2d8b7e1f0c93")
_AGENT = re.compile(r"/internal/v1/agents/([0-9a-f-]{36})")


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _error(status: int, code: str, message: str) -> httpx.Response:
    return httpx.Response(status, json={"error": {"code": code, "message": message, "details": []}})


class FakeRegistry:
    def __init__(self) -> None:
        self.agents: dict[str, dict[str, Any]] = {}
        self.down = False
        self.requests: list[tuple[str, str]] = []

    # ---- state -----------------------------------------------------------------------------

    def register(
        self,
        tenant: UUID,
        owner: UUID,
        name: str,
        *,
        kind: str = "external",
        visibility: str = "tenant",
        lifecycle: str = "active",
        team: str | None = None,
        provider: str | None = None,
        capabilities: Iterable[str] = (),
        tags: Iterable[str] = (),
    ) -> dict[str, Any]:
        now = _now()
        native = kind == "native"
        agent = {
            "id": str(uuid4()),
            "tenant_id": str(tenant),
            "kind": kind,
            "name": name,
            "description": f"Synthetic agent {name}.",
            "owner_id": str(owner),
            "team": team,
            "tags": list(tags),
            "capabilities": list(capabilities),
            "provider": provider,
            "protocol": None if native else "a2a",
            "endpoint_url": None if native else "https://agents.example.com/a2a",
            "visibility": visibility,
            "lifecycle": lifecycle,
            "provenance": {
                "source": "studio" if native else "manual",
                "registered_by": str(owner),
                "import_id": None,
                "card_digest": None,
                "untrusted_fields": [],
            },
            "execution": {"mode": "hosted" if native else "external", "endpoint_verified": False},
            "latest_version": None,
            "revision": 1,
            "created_at": now,
            "updated_at": now,
            "grants": [],
            "versions": [],
        }
        self.agents[agent["id"]] = agent
        return agent

    def _touch(self, agent: dict[str, Any]) -> None:
        agent["revision"] += 1
        agent["updated_at"] = _now()

    def publish(self, agent_id: str, *, tools: Iterable[str] = ("files.read",)) -> dict[str, Any]:
        agent = self.agents[agent_id]
        number = len(agent["versions"]) + 1
        native = agent["kind"] == "native"
        version = {
            "agent_id": agent_id,
            "version": number,
            "status": "published",
            "digest": "sha256:" + hashlib.sha256(f"{agent_id}:{number}".encode()).hexdigest(),
            "source": "studio" if native else "manual",
            "published_by": agent["owner_id"],
            "published_at": _now(),
            "withdrawn_at": None,
            "model": {"provider": "local", "name": "echo"} if native else None,
            "tools": list(tools),
            "capabilities": list(agent["capabilities"]),
        }
        agent["versions"].insert(0, version)
        agent["latest_version"] = number
        if agent["lifecycle"] == "draft":
            agent["lifecycle"] = "active"
        self._touch(agent)
        return version

    def withdraw(self, agent_id: str, number: int) -> dict[str, Any]:
        agent = self.agents[agent_id]
        version = next(item for item in agent["versions"] if item["version"] == number)
        version["status"] = "withdrawn"
        version["withdrawn_at"] = _now()
        published = [item["version"] for item in agent["versions"] if item["status"] == "published"]
        agent["latest_version"] = max(published, default=None)
        self._touch(agent)
        return version

    def update(self, agent_id: str, **fields: Any) -> None:
        agent = self.agents[agent_id]
        agent.update(fields)
        self._touch(agent)

    def grant(self, agent_id: str, user: UUID, permission: str) -> None:
        agent = self.agents[agent_id]
        agent["grants"] = [g for g in agent["grants"] if g["user_id"] != str(user)]
        agent["grants"].append(
            {
                "agent_id": agent_id,
                "user_id": str(user),
                "permission": permission,
                "granted_by": agent["owner_id"],
                "granted_at": _now(),
            }
        )
        self._touch(agent)

    def event(self, ref: str, agent_id: str, **extra: Any) -> EventEnvelope:
        agent = self.agents[agent_id]
        if ref == "agent.registered.v1":
            data = {
                "agent_id": agent_id,
                "kind": agent["kind"],
                "owner_id": agent["owner_id"],
                "name": agent["name"],
                "protocol": agent["protocol"],
            }
        elif ref == "agent.updated.v1":
            data = {
                "agent_id": agent_id,
                "revision": agent["revision"],
                "changes": extra.get("changes", ["visibility"]),
                "visibility": agent["visibility"],
                "lifecycle": agent["lifecycle"],
                "updated_by": agent["owner_id"],
            }
        else:
            number = extra["version"]
            version = next(item for item in agent["versions"] if item["version"] == number)
            data = {"agent_id": agent_id, "version": number, "digest": version["digest"]}
            if ref == "agent.version.published.v1":
                data |= {"kind": agent["kind"], "published_by": agent["owner_id"]}
            else:
                data |= {"withdrawn_by": agent["owner_id"], "revision": agent["revision"]}
        return EventEnvelope.new(
            ref, producer="registry", tenant_id=UUID(agent["tenant_id"]), data=data
        )

    # ---- access rules (contract table in registry openapi) -------------------------------

    def decide(self, body: dict[str, Any]) -> dict[str, Any]:
        agent = self.agents.get(body["agent_id"])
        result: dict[str, Any] = {
            "agent_id": body["agent_id"],
            "version": None,
            "version_status": None,
            "digest": None,
            "kind": None,
            "endpoint": None,
        }

        def deny(reason: str) -> dict[str, Any]:
            return {**result, "decision": "deny", "reason": reason}

        if agent is None or agent["tenant_id"] != body["tenant_id"]:
            return deny("not_found")
        result["kind"] = agent["kind"]
        user, role = body["principal"]["user_id"], body["principal"]["role"]
        permission = next((g["permission"] for g in agent["grants"] if g["user_id"] == user), None)
        owner = agent["owner_id"] == user
        visible = (
            role == "admin"
            or owner
            or permission == "manage"
            or agent["visibility"] == "tenant"
            or (agent["visibility"] == "restricted" and permission is not None)
        )
        if not visible:
            return deny("not_visible")
        action = body["action"]
        if action in ("manage", "publish"):
            if role == "viewer":
                return deny("role_insufficient")
            if not (role == "admin" or owner or permission == "manage"):
                return deny("not_owner")
            if action == "publish" and agent["lifecycle"] == "retired":
                return deny("agent_retired")
        if action == "launch":
            if agent["lifecycle"] == "retired":
                return deny("agent_retired")
            if agent["lifecycle"] not in LAUNCHABLE:
                return deny("agent_not_launchable")
            number = body.get("version") or agent["latest_version"]
            if number is None:
                return deny("no_published_version")
            version = next((v for v in agent["versions"] if v["version"] == number), None)
            if version is None:
                return deny("version_not_found")
            result |= {"version": number, "version_status": version["status"]}
            if version["status"] != "published":
                return deny("version_withdrawn")
            result["digest"] = version["digest"]
            result["endpoint"] = version.get("endpoint")
        return {**result, "decision": "allow", "reason": "allowed"}

    # ---- HTTP ------------------------------------------------------------------------------

    def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.requests.append((request.method, path))
        if path == "/health/live":
            return httpx.Response(503 if self.down else 200, json={"status": "ok"})
        if self.down:
            return _error(503, "unavailable", "Registry is down.")
        if request.headers.get("authorization") != f"Bearer {SERVICE_TOKEN}":
            return _error(401, "unauthenticated", "Service token required.")
        params = request.url.params
        if request.method == "GET" and path == "/internal/v1/catalog/agents":
            tenant = params.get("tenant_id")
            items = [a for a in self.agents.values() if tenant in (None, a["tenant_id"])]
            start = int(params.get("cursor") or 0)
            limit = int(params.get("limit") or 100)
            page = items[start : start + limit]
            more = start + limit < len(items)
            return httpx.Response(
                200,
                json={
                    "items": copy.deepcopy(page),
                    "next_cursor": str(start + limit) if more else None,
                },
            )
        match = _AGENT.fullmatch(path)
        if request.method == "GET" and match:
            agent = self.agents.get(match.group(1))
            if agent is None or agent["tenant_id"] != params.get("tenant_id"):
                return _error(404, "not_found", "Agent not found.")
            return httpx.Response(200, json=copy.deepcopy(agent))
        if request.method == "POST" and path == "/internal/v1/access-checks":
            import json

            return httpx.Response(200, json=self.decide(json.loads(request.content)))
        return _error(404, "not_found", "No such route.")


def approval_event(
    tenant_id: UUID,
    agent_id: str,
    version: int,
    *,
    digest: str | None,
    decision: str = "revoked",
    action: str | None = "agent.list",
    scope: str = "general",
) -> EventEnvelope:
    """`approval.decided.v1` as governance publishes it (`action` and `digest` are optional)."""
    data: dict[str, Any] = {
        "approval_id": str(uuid4()),
        "agent_id": agent_id,
        "agent_version": version,
        "decision": decision,
        "scope": scope,
        "decided_by": str(REVIEWER),
        "digest": digest,
    }
    if action is not None:
        data["action"] = action
    return EventEnvelope.new(
        "approval.decided.v1", producer="governance", tenant_id=tenant_id, data=data
    )
