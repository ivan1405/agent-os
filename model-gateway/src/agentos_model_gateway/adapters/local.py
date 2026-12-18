"""Deterministic local provider: no keys, no network. Every completion is labelled simulated.

The same request always yields the same response and usage:
- If tools are offered and no tool result is in the conversation yet, it calls the first tool,
  filling required string arguments from the latest user text.
- Otherwise it answers with fingerprints of the instructions and the input (never the text
  itself) plus a short summary of any tool results.
- Tokens are estimated as ceil(characters / 4); cache tokens are always zero.
"""

import hashlib
import json
import math
from typing import Any

from agentos_model_gateway.domain.models import (
    Completion,
    CompletionRequest,
    ErrorKind,
    Message,
    Outcome,
    ProviderError,
    ToolCall,
    ToolSpec,
    Usage,
)

LOCAL_MODELS = ("deterministic", "sim-small", "sim-large")


def fingerprint(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def estimate_tokens(characters: int) -> int:
    return math.ceil(characters / 4)


def _input_characters(request: CompletionRequest) -> int:
    total = len(request.instructions)
    for message in request.messages:
        total += len(message.text or "")
        total += sum(len(json.dumps(call.arguments, sort_keys=True)) for call in message.tool_calls)
    for tool in request.tools:
        total += len(tool.name) + len(tool.description)
        total += len(json.dumps(tool.input_schema, sort_keys=True))
    return total


def _latest_user_text(messages: tuple[Message, ...]) -> str:
    for message in reversed(messages):
        if message.role == "user" and message.text:
            return message.text
    return ""


def _arguments(tool: ToolSpec, text: str) -> dict[str, Any] | None:
    properties = tool.input_schema.get("properties")
    properties = properties if isinstance(properties, dict) else {}
    required = tool.input_schema.get("required")
    names = (
        [name for name in required if isinstance(name, str)] if isinstance(required, list) else []
    )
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


class LocalProvider:
    name = "local"
    simulated = True

    def supports(self, model: str) -> bool:
        return model in LOCAL_MODELS

    async def complete(self, request: CompletionRequest) -> Completion:
        if not self.supports(request.model):
            raise ProviderError(ErrorKind.NOT_FOUND, Outcome.NOT_PROCESSED, self.name)
        input_tokens = estimate_tokens(_input_characters(request))
        user_text = _latest_user_text(request.messages)
        tool_results = [message for message in request.messages if message.role == "tool"]
        if request.tools and not tool_results:
            tool = request.tools[0]
            arguments = _arguments(tool, user_text)
            if arguments is not None:
                seed = f"{request.instructions}\x00{user_text}\x00{tool.name}"
                call = ToolCall(
                    call_id=f"call_{hashlib.sha256(seed.encode()).hexdigest()[:24]}",
                    name=tool.name,
                    arguments=arguments,
                )
                output = len(tool.name) + len(json.dumps(arguments, sort_keys=True))
                return Completion(
                    provider=self.name,
                    model=request.model,
                    simulated=True,
                    text=None,
                    tool_calls=(call,),
                    stop_reason="tool_use",
                    usage=Usage(input_uncached=input_tokens, output=estimate_tokens(output)),
                    provider_request_id=None,
                )
        text = (
            f"Simulated {request.model} response; no model was called. "
            f"Instructions {fingerprint(request.instructions)}, input {fingerprint(user_text)}."
        )
        if tool_results:
            summaries = "; ".join((message.text or "")[:300] for message in tool_results)
            text += f" Tool results ({len(tool_results)}): {summaries}"
        if request.model == "sim-large":
            text += " Detailed mode."
        stop_reason: Any = "end"
        limit = request.max_output_tokens * 4
        if len(text) > limit:
            text, stop_reason = text[:limit], "max_tokens"
        return Completion(
            provider=self.name,
            model=request.model,
            simulated=True,
            text=text,
            tool_calls=(),
            stop_reason=stop_reason,
            usage=Usage(input_uncached=input_tokens, output=estimate_tokens(len(text))),
            provider_request_id=None,
        )
