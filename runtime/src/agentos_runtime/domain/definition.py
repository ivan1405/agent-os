"""The immutable agent definition runtime executes (published by studio through registry)."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from uuid import UUID


class DefinitionError(ValueError):
    """The published snapshot is not executable."""


@dataclass(frozen=True, slots=True)
class Limits:
    timeout_ms: int = 60_000
    max_output_tokens: int = 1024
    max_steps: int = 4
    max_tool_calls: int = 8


@dataclass(frozen=True, slots=True)
class AgentDefinition:
    name: str
    instructions: str
    provider: str
    model: str
    tools: tuple[str, ...]
    input_schema: dict[str, Any]
    limits: Limits

    @classmethod
    def parse(cls, data: Mapping[str, Any]) -> "AgentDefinition":
        try:
            model = data["model"]
            limits = data.get("limits") or {}
            definition = cls(
                name=str(data["name"]),
                instructions=str(data["instructions"]),
                provider=str(model["provider"]),
                model=str(model["model"]),
                tools=tuple(str(tool) for tool in data.get("tools") or ()),
                input_schema=dict(data.get("input_schema") or {"type": "object"}),
                limits=Limits(
                    timeout_ms=_bounded(limits.get("timeout_ms", 60_000), 1_000, 300_000),
                    max_output_tokens=_bounded(limits.get("max_output_tokens", 1024), 1, 32_768),
                    max_steps=_bounded(limits.get("max_steps", 4), 1, 8),
                    max_tool_calls=_bounded(limits.get("max_tool_calls", 8), 0, 16),
                ),
            )
        except (KeyError, TypeError, AttributeError) as exc:
            raise DefinitionError("malformed agent definition") from exc
        return definition


def _bounded(value: object, low: int, high: int) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise TypeError("limit must be an integer")
    return min(max(value, low), high)


@dataclass(frozen=True, slots=True)
class PublishedVersion:
    """What registry returns for a launch: the snapshot plus Core's approval requirement."""

    agent_id: UUID
    version: int
    digest: str
    approval_required: bool
    definition: AgentDefinition
    raw_definition: dict[str, Any]
