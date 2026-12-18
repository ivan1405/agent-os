"""OpenAI Responses API adapter (POST /v1/responses), stateless (`store: false`).

Checked against https://developers.openai.com/api/reference/resources/responses/methods/create
and https://platform.openai.com/docs/guides/error-codes.
"""

import json
from typing import Any

import httpx

from agentos_model_gateway.adapters.http import (
    error_object,
    json_object,
    known,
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

OPENAI_BASE_URL = "https://api.openai.com/v1"
NAME = "openai"
_BILLING_CODES = frozenset(
    {
        "insufficient_quota",
        "credit_balance_exhausted",
        "organization_spend_limit_exceeded",
        "project_spend_limit_exceeded",
        "api_key_spend_limit_exceeded",
        "organization_usage_limit_exceeded",
    }
)
_CLIENT_ERRORS = {
    400: ErrorKind.INVALID_REQUEST,
    401: ErrorKind.AUTHENTICATION,
    403: ErrorKind.PERMISSION,
    404: ErrorKind.NOT_FOUND,
    413: ErrorKind.REQUEST_TOO_LARGE,
}


def build_body(request: CompletionRequest) -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    for message in request.messages:
        if message.role == "tool":
            items.append(
                {
                    "type": "function_call_output",
                    "call_id": message.tool_call_id,
                    "output": message.text or "",
                }
            )
            continue
        if message.text:
            items.append({"role": message.role, "content": message.text})
        for call in message.tool_calls:
            items.append(
                {
                    "type": "function_call",
                    "call_id": call.call_id,
                    "name": call.name,
                    "arguments": json.dumps(call.arguments),
                }
            )
    body: dict[str, Any] = {
        "model": request.model,
        "input": items,
        "max_output_tokens": request.max_output_tokens,
        "store": False,
    }
    if request.instructions:
        body["instructions"] = request.instructions
    if request.tools:
        body["tools"] = [
            {
                "type": "function",
                "name": tool.name,
                "description": tool.description,
                "parameters": tool.input_schema,
                "strict": False,
            }
            for tool in request.tools
        ]
    return body


def error_from_response(response: httpx.Response) -> ProviderError:
    status = response.status_code
    code = safe_code(error_object(response).get("code"))
    request_id = response.headers.get("x-request-id")
    if status == 429:
        kind = ErrorKind.BILLING if code in _BILLING_CODES else ErrorKind.RATE_LIMITED
        outcome = Outcome.NOT_PROCESSED
    elif status == 503:
        kind, outcome = ErrorKind.OVERLOADED, Outcome.NOT_PROCESSED
    elif status == 504:
        kind, outcome = ErrorKind.TIMEOUT, Outcome.UNKNOWN
    elif status >= 500:
        kind, outcome = ErrorKind.SERVER_ERROR, Outcome.UNKNOWN
    else:
        kind, outcome = _CLIENT_ERRORS.get(status, ErrorKind.INVALID_REQUEST), Outcome.NOT_PROCESSED
    return ProviderError(
        kind,
        outcome,
        NAME,
        provider_status=status,
        provider_request_id=request_id,
        retry_after_seconds=retry_after(response),
        details={"provider_code": code} if code else {},
    )


def _usage(data: dict[str, Any]) -> Usage | None:
    usage = data.get("usage")
    if not isinstance(usage, dict):
        return None
    total = known(usage, "input_tokens")
    cached = known(usage.get("input_tokens_details"), "cached_tokens")
    # Cached tokens are part of input_tokens; without them the split is unknown. The Responses
    # API has no cache-write charge, so cache_write is a reported zero.
    uncached = None if total is None or cached is None else max(total - cached, 0)
    return Usage(
        input_uncached=uncached,
        cache_read=cached,
        cache_write=0,
        output=known(usage, "output_tokens"),
        reasoning=known(usage.get("output_tokens_details"), "reasoning_tokens"),
    )


def parse_response(
    data: dict[str, Any], request: CompletionRequest, request_id: str | None
) -> Completion:
    def invalid() -> ProviderError:
        return ProviderError(
            ErrorKind.INVALID_RESPONSE, Outcome.UNKNOWN, NAME, provider_request_id=request_id
        )

    status = data.get("status")
    if status == "failed":
        code = safe_code((data.get("error") or {}).get("code"))
        kind = ErrorKind.RATE_LIMITED if code == "rate_limit_exceeded" else ErrorKind.SERVER_ERROR
        raise ProviderError(
            kind,
            Outcome.NOT_PROCESSED if code == "rate_limit_exceeded" else Outcome.UNKNOWN,
            NAME,
            provider_status=200,
            provider_request_id=request_id,
            details={"provider_code": code} if code else {},
        )
    if status not in ("completed", "incomplete"):
        raise invalid()
    texts: list[str] = []
    calls: list[ToolCall] = []
    refused = False
    output = data.get("output")
    for item in output if isinstance(output, list) else []:
        if not isinstance(item, dict):
            continue
        if item.get("type") == "message":
            content = item.get("content")
            for part in content if isinstance(content, list) else []:
                if not isinstance(part, dict):
                    continue
                if part.get("type") == "output_text" and isinstance(part.get("text"), str):
                    texts.append(part["text"])
                elif part.get("type") == "refusal":
                    refused = True
                    if isinstance(part.get("refusal"), str):
                        texts.append(part["refusal"])
        elif item.get("type") == "function_call":
            try:
                arguments = json.loads(item.get("arguments") or "{}")
            except (TypeError, ValueError):
                raise invalid() from None
            call_id, name = item.get("call_id"), item.get("name")
            if not isinstance(arguments, dict) or not isinstance(call_id, str):
                raise invalid()
            if not isinstance(name, str):
                raise invalid()
            calls.append(ToolCall(call_id=call_id, name=name, arguments=arguments))
    stop_reason: StopReason
    if status == "incomplete":
        reason = (data.get("incomplete_details") or {}).get("reason")
        stop_reason = {"max_output_tokens": "max_tokens", "content_filter": "refusal"}.get(
            reason if isinstance(reason, str) else "", "other"
        )  # type: ignore[assignment]
    elif refused:
        stop_reason = "refusal"
    elif calls:
        stop_reason = "tool_use"
    else:
        stop_reason = "end"
    model = data.get("model")
    return Completion(
        provider=NAME,
        model=model if isinstance(model, str) and model else request.model,
        simulated=False,
        text="".join(texts) if texts else None,
        tool_calls=tuple(calls),
        stop_reason=stop_reason,
        usage=_usage(data),
        provider_request_id=request_id,
    )


class OpenAIProvider:
    name = NAME
    simulated = False

    def __init__(
        self,
        http: httpx.AsyncClient,
        api_key: str,
        *,
        base_url: str = OPENAI_BASE_URL,
        models: frozenset[str] | None = None,
    ) -> None:
        self._http = http
        self._api_key = api_key
        self._url = f"{base_url.rstrip('/')}/responses"
        self._models = models

    def supports(self, model: str) -> bool:
        return self._models is None or model in self._models

    async def complete(self, request: CompletionRequest) -> Completion:
        response = await post_json(
            self._http,
            NAME,
            self._url,
            headers={"Authorization": f"Bearer {self._api_key}"},
            body=build_body(request),
            timeout_seconds=request.timeout_seconds,
        )
        if response.status_code >= 400:
            raise error_from_response(response)
        request_id = response.headers.get("x-request-id")
        return parse_response(json_object(response, NAME, request_id), request, request_id)
