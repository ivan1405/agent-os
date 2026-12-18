"""Built-in deterministic provider for `local` models (brief 3.6): runtime executes a published
version without model-gateway or live inference. No keys, no network; results are simulated.

The same call always yields the same result:
- If tools are offered and no tool result is in the conversation yet, it calls the first tool,
  filling required string arguments from the latest user text.
- Otherwise it answers with fingerprints of the instructions and input (never the text itself)
  plus a short summary of tool results.
- Tokens are estimated as ceil(characters / 4); cache tokens are always zero.
"""

import hashlib
import json
import math
from typing import Any

from agentos_runtime.application.ports import (
    ModelCall,
    ModelFailure,
    ModelGateway,
    ModelResult,
    ToolCall,
)
from agentos_runtime.domain.pricing import Tokens
from agentos_runtime.domain.runs import ErrorCode

LOCAL_MODELS = frozenset({"deterministic", "sim-small", "sim-large"})


def fingerprint(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def estimate_tokens(characters: int) -> int:
    return math.ceil(characters / 4)


def _characters(call: ModelCall) -> int:
    parts: list[Any] = [*call.messages, *call.tools]
    return len(call.instructions) + sum(len(json.dumps(p, sort_keys=True)) for p in parts)


def _arguments(schema: dict[str, Any], text: str) -> dict[str, Any] | None:
    properties = schema.get("properties")
    properties = properties if isinstance(properties, dict) else {}
    required = schema.get("required")
    names = [n for n in required if isinstance(n, str)] if isinstance(required, list) else []
    arguments: dict[str, Any] = {}
    for name in names:
        spec = properties.get(name)
        if not isinstance(spec, dict) or spec.get("type") != "string":
            return None
        limit = spec.get("maxLength")
        value = text[: limit if isinstance(limit, int) and limit > 0 else 200]
        if not value:
            return None
        arguments[name] = value
    return arguments


class BuiltinLocalProvider:
    async def complete(self, call: ModelCall) -> ModelResult:
        if call.provider != "local" or call.model not in LOCAL_MODELS:
            raise ModelFailure(ErrorCode.MODEL_NOT_CONFIGURED, processed=False, retryable=False)
        input_tokens = estimate_tokens(_characters(call))
        user_text = next(
            (str(m.get("text") or "") for m in reversed(call.messages) if m.get("role") == "user"),
            "",
        )
        tool_results = [m for m in call.messages if m.get("role") == "tool"]
        if call.tools and not tool_results:
            tool = call.tools[0]
            arguments = _arguments(tool.get("input_schema") or {}, user_text)
            if arguments is not None:
                name = str(tool["name"])
                seed = f"{call.instructions}\x00{user_text}\x00{name}"
                serialized = json.dumps(arguments, sort_keys=True)
                return ModelResult(
                    provider="local",
                    model=call.model,
                    simulated=True,
                    text=None,
                    tool_calls=[
                        ToolCall(
                            f"call_{hashlib.sha256(seed.encode()).hexdigest()[:24]}",
                            name,
                            arguments,
                        )
                    ],
                    stop_reason="tool_use",
                    tokens=Tokens(
                        input_uncached=input_tokens,
                        output=estimate_tokens(len(name) + len(serialized)),
                    ),
                    latency_ms=0,
                )
        text = (
            f"Simulated {call.model} response; no model was called. "
            f"Instructions {fingerprint(call.instructions)}, input {fingerprint(user_text)}."
        )
        if tool_results:
            summaries = "; ".join(str(m.get("text") or "")[:300] for m in tool_results)
            text += f" Tool results ({len(tool_results)}): {summaries}"
        stop_reason = "end"
        limit = call.max_output_tokens * 4
        if len(text) > limit:
            text, stop_reason = text[:limit], "max_tokens"
        return ModelResult(
            provider="local",
            model=call.model,
            simulated=True,
            text=text,
            tool_calls=[],
            stop_reason=stop_reason,
            tokens=Tokens(input_uncached=input_tokens, output=estimate_tokens(len(text))),
            latency_ms=0,
        )


class RoutingGateway:
    """`local` models run in-process; every other provider goes through model-gateway."""

    def __init__(self, local: ModelGateway, remote: ModelGateway) -> None:
        self._local = local
        self._remote = remote

    async def complete(self, call: ModelCall) -> ModelResult:
        target = self._local if call.provider == "local" else self._remote
        return await target.complete(call)
