"""Fakes for sibling services, implementing runtime's ports exactly as the proposed contracts."""

import asyncio
import hashlib
import json
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID

from agentos_runtime.application.ports import (
    Actor,
    AgentNotFound,
    Approval,
    DependencyUnavailable,
    LaunchDenied,
    ModelCall,
    ModelResult,
)
from agentos_runtime.domain.definition import AgentDefinition, PublishedVersion
from agentos_runtime.domain.pricing import Tokens

AGENT = UUID("7a1b2c3d-0000-4000-8000-00000000000a")


def definition(
    instructions: str = "Answer in one sentence.",
    *,
    model: str = "sim-small",
    tools: list[str] | None = None,
    timeout_ms: int = 30_000,
) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "name": "Catalog helper",
        "instructions": instructions,
        "model": {"provider": "local", "model": model},
        "tools": tools or [],
        "input_schema": {
            "type": "object",
            "required": ["question"],
            "properties": {"question": {"type": "string", "maxLength": 500}},
            "additionalProperties": False,
        },
        "limits": {"timeout_ms": timeout_ms, "max_output_tokens": 256},
    }


def digest_of(data: dict[str, Any]) -> str:
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()


class FakeRegistry:
    def __init__(self) -> None:
        self.versions: dict[tuple[UUID, UUID, int], dict[str, Any]] = {}
        self.withdrawn: set[tuple[UUID, UUID, int]] = set()
        self.denied_users: set[UUID] = set()
        self.approval_required: set[UUID] = set()
        self.available = True
        self.calls = 0

    def publish(self, tenant: UUID, data: dict[str, Any], agent: UUID = AGENT) -> int:
        version = 1 + max((v for t, a, v in self.versions if (t, a) == (tenant, agent)), default=0)
        self.versions[(tenant, agent, version)] = data
        return version

    def withdraw(self, tenant: UUID, version: int, agent: UUID = AGENT) -> None:
        self.withdrawn.add((tenant, agent, version))

    async def launch(
        self, tenant_id: UUID, agent_id: UUID, version: int, actor: Actor
    ) -> PublishedVersion:
        self.calls += 1
        if not self.available:
            raise DependencyUnavailable("registry")
        key = (tenant_id, agent_id, version)
        if key not in self.versions:
            raise AgentNotFound()
        if key in self.withdrawn:
            raise LaunchDenied("version_withdrawn")
        if actor.user_id in self.denied_users:
            raise LaunchDenied("access_denied")
        data = self.versions[key]
        return PublishedVersion(
            agent_id=agent_id,
            version=version,
            digest=digest_of(data),
            approval_required=tenant_id in self.approval_required,
            definition=AgentDefinition.parse(data),
            raw_definition=data,
        )


class FakeGovernance:
    def __init__(self) -> None:
        self.decisions: dict[tuple[UUID, UUID, int], Approval] = {}
        self.available = True
        self.calls = 0

    def approve(self, tenant: UUID, version: int, digest: str, agent: UUID = AGENT) -> None:
        self.decisions[(tenant, agent, version)] = Approval("approved", version, digest)

    async def approval(
        self, tenant_id: UUID, agent_id: UUID, version: int, digest: str
    ) -> Approval:
        self.calls += 1
        if not self.available:
            raise DependencyUnavailable("governance")
        return self.decisions.get((tenant_id, agent_id, version), Approval("none", None, None))


Behaviour = Callable[[ModelCall], Awaitable[ModelResult]]


def reply(call: ModelCall, text: Any = ..., **overrides: Any) -> ModelResult:
    values: dict[str, Any] = {
        "provider": call.provider,
        "model": call.model,
        "simulated": True,
        "text": f"[{call.model}] {call.instructions}" if text is ... else text,
        "tool_calls": [],
        "stop_reason": "end_turn",
        "tokens": Tokens(input_uncached=1000, output=250),
        "latency_ms": 7,
    }
    values.update(overrides)
    return ModelResult(**values)


class FakeGateway:
    """Counts every provider request. Default: answers with the model and instructions it saw."""

    def __init__(self) -> None:
        self.calls: list[ModelCall] = []
        self.script: list[Behaviour] = []
        self.gate: asyncio.Event | None = None

    async def complete(self, call: ModelCall) -> ModelResult:
        self.calls.append(call)
        if self.gate is not None:
            await self.gate.wait()
        if self.script:
            return await self.script.pop(0)(call)
        return reply(call)
