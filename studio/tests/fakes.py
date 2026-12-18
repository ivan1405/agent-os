"""Registry fake with the semantics of `createNativeAgent` / `createNativeVersion`
(`contracts/http/registry/v1/openapi.yaml`): idempotent per key and body, 409 for a reused key
with a different body, versions numbered 1, 2, 3... per agent."""

import hashlib
import json
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from agentos_studio.application.ports import (
    PublishedVersion,
    RegistryRejected,
    RegistryUnavailable,
)

PUBLISHED_AT = datetime(2026, 12, 18, 20, 0, tzinfo=UTC)


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


class FakeRegistry:
    def __init__(self) -> None:
        self.agents: dict[str, tuple[str, UUID]] = {}
        self.registrations: dict[UUID, dict[str, Any]] = {}
        self.versions: dict[str, tuple[str, PublishedVersion]] = {}
        self.bodies: dict[tuple[UUID, int], dict[str, Any]] = {}
        self.calls: list[str] = []
        self.failures: list[Exception] = []
        self.lose_next_response = False

    def _maybe_fail(self) -> None:
        if self.failures:
            raise self.failures.pop(0)

    async def create_agent(self, body: dict[str, Any], key: str) -> UUID:
        self.calls.append("create_agent")
        self._maybe_fail()
        if key in self.agents:
            text, agent_id = self.agents[key]
            if text != canonical(body):
                raise RegistryRejected(409, [])
            return agent_id
        agent_id = uuid4()
        self.agents[key] = (canonical(body), agent_id)
        self.registrations[agent_id] = body
        return agent_id

    async def publish_version(
        self, agent_id: UUID, body: dict[str, Any], key: str
    ) -> PublishedVersion:
        self.calls.append("publish_version")
        self._maybe_fail()
        if key in self.versions:
            text, version = self.versions[key]
            if text != canonical(body):
                raise RegistryRejected(409, [])
            return version
        number = 1 + sum(1 for agent, _ in self.bodies if agent == agent_id)
        digest = "sha256:" + hashlib.sha256(canonical(body["snapshot"]).encode()).hexdigest()
        version = PublishedVersion(agent_id, number, digest, PUBLISHED_AT)
        self.versions[key] = (canonical(body), version)
        self.bodies[(agent_id, number)] = body
        if self.lose_next_response:
            self.lose_next_response = False
            raise RegistryUnavailable()
        return version

    def snapshot(self, agent_id: UUID, version: int) -> dict[str, Any]:
        snapshot: dict[str, Any] = self.bodies[(agent_id, version)]["snapshot"]
        return snapshot
