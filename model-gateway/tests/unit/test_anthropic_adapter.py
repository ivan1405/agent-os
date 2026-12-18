import json
from dataclasses import replace
from typing import Any

import httpx
import pytest

from agentos_model_gateway.adapters.anthropic import AnthropicProvider, build_body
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

SCHEMA = {
    "type": "object",
    "properties": {"query": {"type": "string"}},
    "required": ["query"],
}
SEARCH = ToolSpec("catalog_search", "Search the synthetic catalog.", SCHEMA)
QUESTION = Message(role="user", text="Which synthetic products are in the hardware category?")
REQUEST = CompletionRequest(
    model="claude-test",
    instructions="Be concise and cite product ids.",
    messages=(QUESTION,),
    tools=(SEARCH,),
    max_output_tokens=256,
    timeout_seconds=5.0,
)
MESSAGE: dict[str, Any] = {
    "id": "msg_synthetic_1",
    "type": "message",
    "role": "assistant",
    "model": "claude-test-20261001",
    "content": [
        {"type": "thinking", "thinking": "synthetic", "signature": "sig"},
        {"type": "text", "text": "Two products."},
    ],
    "stop_reason": "end_turn",
    "stop_sequence": None,
    "usage": {
        "input_tokens": 50,
        "cache_creation_input_tokens": 100,
        "cache_read_input_tokens": 200,
        "output_tokens": 30,
        "output_tokens_details": {"thinking_tokens": 5},
    },
}


def provider_for(handler: Any) -> tuple[AnthropicProvider, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        result: httpx.Response = handler(request)
        return result

    http = httpx.AsyncClient(transport=httpx.MockTransport(record))
    return AnthropicProvider(http, "sk-ant-synthetic", base_url="https://anthropic.test"), seen


async def test_sends_a_versioned_messages_request_without_sampling_parameters() -> None:
    provider, seen = provider_for(lambda _: httpx.Response(200, json=MESSAGE))
    call = ToolCall("toolu_1", "catalog_search", {"query": "hardware"})
    messages = (
        QUESTION,
        Message(role="assistant", tool_calls=(call,)),
        Message(role="tool", tool_call_id="toolu_1", text='{"count": 2}'),
    )

    await provider.complete(replace(REQUEST, messages=messages))

    sent = seen[0]
    assert str(sent.url) == "https://anthropic.test/v1/messages"
    assert sent.headers["anthropic-version"] == "2026-10-21"
    assert sent.headers["authorization"] == "Bearer sk-ant-synthetic"
    assert "x-api-key" not in sent.headers
    assert json.loads(sent.content) == {
        "model": "claude-test",
        "max_tokens": 256,
        "system": "Be concise and cite product ids.",
        "messages": [
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": "Which synthetic products are in the hardware category?",
                    }
                ],
            },
            {
                "role": "assistant",
                "content": [
                    {
                        "type": "tool_use",
                        "id": "toolu_1",
                        "name": "catalog_search",
                        "input": {"query": "hardware"},
                    }
                ],
            },
            {
                "role": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": "toolu_1",
                        "content": '{"count": 2}',
                        "is_error": False,
                    }
                ],
            },
        ],
        "tools": [
            {
                "name": "catalog_search",
                "description": "Search the synthetic catalog.",
                "input_schema": SCHEMA,
            }
        ],
    }


def test_consecutive_tool_results_share_one_user_turn() -> None:
    calls = (ToolCall("a", "catalog_search", {}), ToolCall("b", "catalog_search", {}))
    request = replace(
        REQUEST,
        tools=(),
        instructions="",
        messages=(
            QUESTION,
            Message(role="assistant", text="Checking.", tool_calls=calls),
            Message(role="tool", tool_call_id="a", text="1"),
            Message(role="tool", tool_call_id="b", text="2", is_error=True),
        ),
    )

    body = build_body(request)

    assert [message["role"] for message in body["messages"]] == ["user", "assistant", "user"]
    assert [block["type"] for block in body["messages"][1]["content"]] == [
        "text",
        "tool_use",
        "tool_use",
    ]
    assert body["messages"][2]["content"] == [
        {"type": "tool_result", "tool_use_id": "a", "content": "1", "is_error": False},
        {"type": "tool_result", "tool_use_id": "b", "content": "2", "is_error": True},
    ]
    assert "system" not in body and "tools" not in body


async def test_normalizes_text_cache_and_thinking_usage() -> None:
    provider, _ = provider_for(
        lambda _: httpx.Response(200, json=MESSAGE, headers={"request-id": "req_ant_1"})
    )

    completion = await provider.complete(REQUEST)

    assert completion == Completion(
        provider="anthropic",
        model="claude-test-20261001",
        simulated=False,
        text="Two products.",
        tool_calls=(),
        stop_reason="end",
        usage=Usage(input_uncached=50, cache_read=200, cache_write=100, output=30, reasoning=5),
        provider_request_id="req_ant_1",
    )


@pytest.mark.parametrize(
    ("changes", "expected_stop", "expected_calls"),
    [
        (
            {
                "content": [
                    {
                        "type": "tool_use",
                        "id": "toolu_9",
                        "name": "catalog_search",
                        "input": {"query": "hardware"},
                    }
                ],
                "stop_reason": "tool_use",
            },
            "tool_use",
            (ToolCall("toolu_9", "catalog_search", {"query": "hardware"}),),
        ),
        ({"stop_reason": "refusal"}, "refusal", ()),
        ({"stop_reason": "max_tokens"}, "max_tokens", ()),
        ({"stop_reason": "pause_turn"}, "other", ()),
    ],
)
async def test_maps_stop_reasons(
    changes: dict[str, Any], expected_stop: str, expected_calls: tuple[ToolCall, ...]
) -> None:
    provider, _ = provider_for(lambda _: httpx.Response(200, json=MESSAGE | changes))

    completion = await provider.complete(REQUEST)

    assert (completion.stop_reason, completion.tool_calls) == (expected_stop, expected_calls)


def error(error_type: str, **details: str) -> dict[str, Any]:
    body: dict[str, Any] = {"type": error_type, "message": "Echo of the synthetic prompt"}
    if details:
        body["details"] = details
    return {"type": "error", "error": body, "request_id": "req_body"}


@pytest.mark.parametrize(
    ("status", "body", "headers", "expected"),
    [
        (
            529,
            error("overloaded_error"),
            {},
            (ErrorKind.OVERLOADED, Outcome.NOT_PROCESSED, True),
        ),
        (
            529,
            error("overloaded_error"),
            {"x-should-retry": "false"},
            (ErrorKind.OVERLOADED, Outcome.NOT_PROCESSED, False),
        ),
        (500, error("api_error"), {}, (ErrorKind.SERVER_ERROR, Outcome.UNKNOWN, False)),
        (500, error("timeout_error"), {}, (ErrorKind.TIMEOUT, Outcome.UNKNOWN, False)),
        (504, error("timeout_error"), {}, (ErrorKind.TIMEOUT, Outcome.UNKNOWN, False)),
        (
            429,
            error("rate_limit_error"),
            {"retry-after": "7"},
            (ErrorKind.RATE_LIMITED, Outcome.NOT_PROCESSED, True),
        ),
        (
            429,
            error("rate_limit_error", error_code="enforced_spend_limit_reached"),
            {},
            (ErrorKind.BILLING, Outcome.NOT_PROCESSED, False),
        ),
        (402, error("billing_error"), {}, (ErrorKind.BILLING, Outcome.NOT_PROCESSED, False)),
        (
            401,
            error("authentication_error"),
            {},
            (ErrorKind.AUTHENTICATION, Outcome.NOT_PROCESSED, False),
        ),
        (
            413,
            error("request_too_large"),
            {},
            (ErrorKind.REQUEST_TOO_LARGE, Outcome.NOT_PROCESSED, False),
        ),
    ],
)
async def test_maps_documented_errors(
    status: int, body: dict[str, Any], headers: dict[str, str], expected: tuple[Any, ...]
) -> None:
    provider, _ = provider_for(
        lambda _: httpx.Response(status, json=body, headers=headers | {"request-id": "req_ant_9"})
    )

    with pytest.raises(ProviderError) as caught:
        await provider.complete(REQUEST)

    exc = caught.value
    assert (exc.kind, exc.outcome, exc.retryable) == expected
    assert (exc.provider_status, exc.provider_request_id) == (status, "req_ant_9")
    assert "synthetic prompt" not in f"{exc} {exc.details}"


async def test_spend_cap_keeps_safe_codes_and_retry_after() -> None:
    body = error("rate_limit_error", error_code="enforced_spend_limit_reached")
    provider, _ = provider_for(
        lambda _: httpx.Response(429, json=body, headers={"retry-after": "7"})
    )

    with pytest.raises(ProviderError) as caught:
        await provider.complete(REQUEST)

    assert caught.value.details == {
        "provider_code": "rate_limit_error",
        "provider_error_code": "enforced_spend_limit_reached",
    }
    assert caught.value.retry_after_seconds == 7.0
    assert str(caught.value) == "anthropic billing (not_processed)"


async def test_unreported_usage_categories_stay_null() -> None:
    usage = {"input_tokens": 50, "output_tokens": 30, "cache_read_input_tokens": None}
    provider, _ = provider_for(lambda _: httpx.Response(200, json={**MESSAGE, "usage": usage}))

    completion = await provider.complete(REQUEST)

    assert completion.usage == Usage(
        input_uncached=50, cache_read=None, cache_write=None, output=30, reasoning=None
    )
