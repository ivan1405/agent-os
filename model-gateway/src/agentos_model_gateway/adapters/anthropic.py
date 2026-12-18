"""Anthropic Messages API adapter (POST /v1/messages, anthropic-version 2026-10-21).

Checked against https://platform.claude.com/docs/en/api/messages,
https://platform.claude.com/docs/en/api/errors and
https://platform.claude.com/docs/en/api/versioning. Version 2026-10-21 rejects `temperature`,
`top_p` and `top_k`, so they are never sent.
"""

from typing import Any

import httpx

from agentos_model_gateway.adapters.http import (
    count,
    error_object,
    json_object,
    post_json,
    retry_after,
    safe_code,
)
from agentos_model_gateway.domain.models import (
    Completion,
    CompletionRequest,
    ErrorKind,
    Outcome,
    ProviderError,
    StopReason,
    ToolCall,
    Usage,
)

ANTHROPIC_BASE_URL = "https://api.anthropic.com"
ANTHROPIC_VERSION = "2026-10-21"
NAME = "anthropic"
_CLIENT_ERRORS = {
    400: ErrorKind.INVALID_REQUEST,
    401: ErrorKind.AUTHENTICATION,
    402: ErrorKind.BILLING,
    403: ErrorKind.PERMISSION,
    404: ErrorKind.NOT_FOUND,
    413: ErrorKind.REQUEST_TOO_LARGE,
}
_STOP_REASONS: dict[str, StopReason] = {
    "end_turn": "end",
    "stop_sequence": "end",
    "tool_use": "tool_use",
    "max_tokens": "max_tokens",
    "model_context_window_exceeded": "max_tokens",
    "refusal": "refusal",
}


def build_body(request: CompletionRequest) -> dict[str, Any]:
    messages: list[dict[str, Any]] = []
    for message in request.messages:
        blocks: list[dict[str, Any]]
        if message.role == "tool":
            role = "user"
            blocks = [
                {
                    "type": "tool_result",
                    "tool_use_id": message.tool_call_id,
                    "content": message.text or "",
                    "is_error": message.is_error,
                }
            ]
        else:
            role = message.role
            blocks = [{"type": "text", "text": message.text}] if message.text else []
            blocks += [
                {"type": "tool_use", "id": call.call_id, "name": call.name, "input": call.arguments}
                for call in message.tool_calls
            ]
        if messages and messages[-1]["role"] == role:
            messages[-1]["content"].extend(blocks)
        else:
            messages.append({"role": role, "content": blocks})
    body: dict[str, Any] = {
        "model": request.model,
        "max_tokens": request.max_output_tokens,
        "messages": messages,
    }
    if request.instructions:
        body["system"] = request.instructions
    if request.tools:
        body["tools"] = [
            {"name": tool.name, "description": tool.description, "input_schema": tool.input_schema}
            for tool in request.tools
        ]
    return body


def error_from_response(response: httpx.Response) -> ProviderError:
    status = response.status_code
    error = error_object(response)
    error_type = safe_code(error.get("type"))
    details = error.get("details")
    error_code = safe_code(details.get("error_code")) if isinstance(details, dict) else None
    if status == 429:
        kind = (
            ErrorKind.BILLING
            if error_code == "enforced_spend_limit_reached"
            else ErrorKind.RATE_LIMITED
        )
        outcome = Outcome.NOT_PROCESSED
    elif status == 529 or error_type == "overloaded_error":
        kind, outcome = ErrorKind.OVERLOADED, Outcome.NOT_PROCESSED
    elif status == 504 or error_type == "timeout_error":
        kind, outcome = ErrorKind.TIMEOUT, Outcome.UNKNOWN
    elif status >= 500:
        kind, outcome = ErrorKind.SERVER_ERROR, Outcome.UNKNOWN
    else:
        kind, outcome = _CLIENT_ERRORS.get(status, ErrorKind.INVALID_REQUEST), Outcome.NOT_PROCESSED
    codes = {"provider_code": error_type} if error_type else {}
    if error_code:
        codes["provider_error_code"] = error_code
    return ProviderError(
        kind,
        outcome,
        NAME,
        provider_status=status,
        provider_request_id=response.headers.get("request-id"),
        retry_after_seconds=retry_after(response),
        provider_allows_retry=response.headers.get("x-should-retry", "").lower() != "false",
        details=codes,
    )


def parse_response(
    data: dict[str, Any], request: CompletionRequest, request_id: str | None
) -> Completion:
    if data.get("type") != "message" or not isinstance(data.get("content"), list):
        raise ProviderError(
            ErrorKind.INVALID_RESPONSE, Outcome.UNKNOWN, NAME, provider_request_id=request_id
        )
    texts: list[str] = []
    calls: list[ToolCall] = []
    for block in data["content"]:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "text" and isinstance(block.get("text"), str):
            texts.append(block["text"])
        elif block.get("type") == "tool_use":
            call_id, name, arguments = block.get("id"), block.get("name"), block.get("input")
            if not (
                isinstance(call_id, str) and isinstance(name, str) and isinstance(arguments, dict)
            ):
                raise ProviderError(
                    ErrorKind.INVALID_RESPONSE,
                    Outcome.UNKNOWN,
                    NAME,
                    provider_request_id=request_id,
                )
            calls.append(ToolCall(call_id=call_id, name=name, arguments=arguments))
    raw_stop = data.get("stop_reason")
    stop_reason = _STOP_REASONS.get(raw_stop if isinstance(raw_stop, str) else "", "other")
    usage_data = data.get("usage")
    usage = (
        Usage(
            input_uncached=count(usage_data, "input_tokens"),
            cache_read=count(usage_data, "cache_read_input_tokens"),
            cache_write=count(usage_data, "cache_creation_input_tokens"),
            output=count(usage_data, "output_tokens"),
            reasoning=count(usage_data.get("output_tokens_details"), "thinking_tokens"),
        )
        if isinstance(usage_data, dict)
        else None
    )
    model = data.get("model")
    return Completion(
        provider=NAME,
        model=model if isinstance(model, str) and model else request.model,
        simulated=False,
        text="".join(texts) if texts else None,
        tool_calls=tuple(calls),
        stop_reason=stop_reason,
        usage=usage,
        provider_request_id=request_id,
    )


class AnthropicProvider:
    name = NAME
    simulated = False

    def __init__(
        self,
        http: httpx.AsyncClient,
        api_key: str,
        *,
        base_url: str = ANTHROPIC_BASE_URL,
        models: frozenset[str] | None = None,
    ) -> None:
        self._http = http
        self._api_key = api_key
        self._url = f"{base_url.rstrip('/')}/v1/messages"
        self._models = models

    def supports(self, model: str) -> bool:
        return self._models is None or model in self._models

    async def complete(self, request: CompletionRequest) -> Completion:
        response = await post_json(
            self._http,
            NAME,
            self._url,
            headers={
                "Authorization": f"Bearer {self._api_key}",
                "anthropic-version": ANTHROPIC_VERSION,
            },
            body=build_body(request),
            timeout_seconds=request.timeout_seconds,
        )
        if response.status_code >= 400:
            raise error_from_response(response)
        request_id = response.headers.get("request-id")
        return parse_response(json_object(response, NAME, request_id), request, request_id)
