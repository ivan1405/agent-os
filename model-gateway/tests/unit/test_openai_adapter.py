import json
from dataclasses import replace
from typing import Any

import httpx
import pytest

from agentos_model_gateway.adapters.openai import OpenAIProvider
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
REQUEST = CompletionRequest(
    model="gpt-test",
    instructions="Be concise and cite product ids.",
    messages=(Message(role="user", text="Which synthetic products are in the hardware category?"),),
    tools=(SEARCH,),
    max_output_tokens=256,
    timeout_seconds=5.0,
)
COMPLETED: dict[str, Any] = {
    "id": "resp_synthetic_1",
    "object": "response",
    "status": "completed",
    "model": "gpt-test-2026-01-01",
    "output": [
        {"type": "reasoning", "id": "rs_1", "summary": []},
        {
            "type": "message",
            "id": "msg_1",
            "status": "completed",
            "role": "assistant",
            "content": [
                {"type": "output_text", "text": "Two products: P-100 and P-200.", "annotations": []}
            ],
        },
    ],
    "usage": {
        "input_tokens": 1000,
        "input_tokens_details": {"cached_tokens": 400},
        "output_tokens": 120,
        "output_tokens_details": {"reasoning_tokens": 30},
        "total_tokens": 1120,
    },
}


def provider_for(
    handler: Any,
) -> tuple[OpenAIProvider, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        result: httpx.Response = handler(request)
        return result

    http = httpx.AsyncClient(transport=httpx.MockTransport(record))
    return OpenAIProvider(http, "sk-synthetic", base_url="https://openai.test/v1"), seen


async def test_sends_a_stateless_responses_request_with_function_items() -> None:
    provider, seen = provider_for(lambda _: httpx.Response(200, json=COMPLETED))
    call = ToolCall("call_1", "catalog_search", {"query": "hardware"})
    messages = (
        *REQUEST.messages,
        Message(role="assistant", tool_calls=(call,)),
        Message(role="tool", tool_call_id="call_1", text='{"count": 2}'),
    )

    await provider.complete(replace(REQUEST, messages=messages))

    sent = seen[0]
    assert (sent.method, str(sent.url)) == ("POST", "https://openai.test/v1/responses")
    assert sent.headers["authorization"] == "Bearer sk-synthetic"
    assert json.loads(sent.content) == {
        "model": "gpt-test",
        "instructions": "Be concise and cite product ids.",
        "input": [
            {
                "role": "user",
                "content": "Which synthetic products are in the hardware category?",
            },
            {
                "type": "function_call",
                "call_id": "call_1",
                "name": "catalog_search",
                "arguments": '{"query": "hardware"}',
            },
            {"type": "function_call_output", "call_id": "call_1", "output": '{"count": 2}'},
        ],
        "max_output_tokens": 256,
        "store": False,
        "tools": [
            {
                "type": "function",
                "name": "catalog_search",
                "description": "Search the synthetic catalog.",
                "parameters": SCHEMA,
                "strict": False,
            }
        ],
    }


async def test_normalizes_text_and_cached_usage() -> None:
    provider, _ = provider_for(
        lambda _: httpx.Response(200, json=COMPLETED, headers={"x-request-id": "req_synthetic_1"})
    )

    completion = await provider.complete(REQUEST)

    assert completion == Completion(
        provider="openai",
        model="gpt-test-2026-01-01",
        simulated=False,
        text="Two products: P-100 and P-200.",
        tool_calls=(),
        stop_reason="end",
        usage=Usage(input_uncached=600, cache_read=400, cache_write=0, output=120, reasoning=30),
        provider_request_id="req_synthetic_1",
    )


async def test_normalizes_function_calls_and_incomplete_responses() -> None:
    call_item = {
        "type": "function_call",
        "id": "fc_1",
        "call_id": "call_abc",
        "name": "catalog_search",
        "arguments": '{"query":"hardware"}',
        "status": "completed",
    }
    tool_provider, _ = provider_for(
        lambda _: httpx.Response(200, json=COMPLETED | {"output": [call_item]})
    )
    cut_provider, _ = provider_for(
        lambda _: httpx.Response(
            200,
            json=COMPLETED
            | {"status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"}},
        )
    )

    called = await tool_provider.complete(REQUEST)
    cut = await cut_provider.complete(REQUEST)

    assert called.tool_calls == (ToolCall("call_abc", "catalog_search", {"query": "hardware"}),)
    assert (called.stop_reason, called.text) == ("tool_use", None)
    assert cut.stop_reason == "max_tokens"


@pytest.mark.parametrize(
    ("status", "error", "headers", "expected"),
    [
        (
            429,
            {"type": "requests", "code": "rate_limit_exceeded"},
            {"retry-after": "2"},
            (ErrorKind.RATE_LIMITED, Outcome.NOT_PROCESSED, True, 2.0),
        ),
        (
            429,
            {"type": "insufficient_quota", "code": "insufficient_quota"},
            {},
            (ErrorKind.BILLING, Outcome.NOT_PROCESSED, False, None),
        ),
        (
            401,
            {"type": "invalid_request_error", "code": "invalid_api_key"},
            {},
            (ErrorKind.AUTHENTICATION, Outcome.NOT_PROCESSED, False, None),
        ),
        (400, {"code": None}, {}, (ErrorKind.INVALID_REQUEST, Outcome.NOT_PROCESSED, False, None)),
        (500, {"code": "server_error"}, {}, (ErrorKind.SERVER_ERROR, Outcome.UNKNOWN, False, None)),
        (503, {"code": None}, {}, (ErrorKind.OVERLOADED, Outcome.NOT_PROCESSED, True, None)),
        (504, {"code": None}, {}, (ErrorKind.TIMEOUT, Outcome.UNKNOWN, False, None)),
    ],
)
async def test_maps_http_errors_without_keeping_provider_messages(
    status: int, error: dict[str, Any], headers: dict[str, str], expected: tuple[Any, ...]
) -> None:
    body = {"error": error | {"message": "Echo of the synthetic prompt"}}
    provider, _ = provider_for(lambda _: httpx.Response(status, json=body, headers=headers))

    with pytest.raises(ProviderError) as caught:
        await provider.complete(REQUEST)

    exc = caught.value
    assert (exc.kind, exc.outcome, exc.retryable, exc.retry_after_seconds) == expected
    assert exc.provider_status == status
    assert "synthetic prompt" not in f"{exc} {exc.details}"


@pytest.mark.parametrize(
    ("failure", "expected"),
    [
        (httpx.ConnectError("refused"), (ErrorKind.CONNECTION, Outcome.NOT_PROCESSED, True)),
        (httpx.ReadTimeout("slow"), (ErrorKind.TIMEOUT, Outcome.UNKNOWN, False)),
        (httpx.RemoteProtocolError("reset"), (ErrorKind.CONNECTION, Outcome.UNKNOWN, False)),
    ],
)
async def test_transport_failures_distinguish_unsent_from_uncertain(
    failure: Exception, expected: tuple[Any, ...]
) -> None:
    def fail(_: httpx.Request) -> httpx.Response:
        raise failure

    provider, _ = provider_for(fail)

    with pytest.raises(ProviderError) as caught:
        await provider.complete(REQUEST)

    assert (caught.value.kind, caught.value.outcome, caught.value.retryable) == expected


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, text="not json"),
        httpx.Response(
            200,
            json=COMPLETED
            | {
                "output": [
                    {
                        "type": "function_call",
                        "call_id": "c",
                        "name": "catalog_search",
                        "arguments": "{oops",
                    }
                ]
            },
        ),
        httpx.Response(
            200, json=COMPLETED | {"status": "failed", "error": {"code": "server_error"}}
        ),
    ],
)
async def test_unusable_success_responses_are_uncertain(response: httpx.Response) -> None:
    provider, _ = provider_for(lambda _: response)

    with pytest.raises(ProviderError) as caught:
        await provider.complete(REQUEST)

    assert caught.value.outcome is Outcome.UNKNOWN
    assert caught.value.retryable is False


@pytest.mark.parametrize(
    ("usage", "expected"),
    [
        (
            {"input_tokens": 1000, "output_tokens": 120},
            Usage(input_uncached=None, cache_read=None, cache_write=0, output=120, reasoning=None),
        ),
        (
            {"input_tokens_details": {"cached_tokens": 400}},
            Usage(input_uncached=None, cache_read=400, cache_write=0, output=None, reasoning=None),
        ),
    ],
)
async def test_unreported_usage_categories_stay_null(
    usage: dict[str, Any], expected: Usage
) -> None:
    provider, _ = provider_for(lambda _: httpx.Response(200, json={**COMPLETED, "usage": usage}))

    completion = await provider.complete(REQUEST)

    assert completion.usage == expected
