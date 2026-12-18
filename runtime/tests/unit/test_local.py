from uuid import UUID

import pytest

from agentos_runtime.adapters.local import BuiltinLocalProvider, RoutingGateway
from agentos_runtime.application.ports import ModelCall, ModelFailure, ModelResult
from agentos_runtime.application.tools import CATALOG_SEARCH
from agentos_runtime.domain.pricing import Tokens
from agentos_runtime.domain.runs import ErrorCode

USER = {"role": "user", "text": '{"text": "Taxi receipt 12.50"}'}
TOOL = {
    "name": CATALOG_SEARCH.function_name,
    "description": CATALOG_SEARCH.description,
    "input_schema": CATALOG_SEARCH.input_schema,
}


def call(**overrides: object) -> ModelCall:
    values: dict[str, object] = {
        "tenant_id": UUID("3f6a1c2e-0000-4000-8000-000000000001"),
        "request_id": "run_x:1",
        "provider": "local",
        "model": "deterministic",
        "instructions": "Answer with the expense category of the receipt.",
        "messages": [USER],
        "tools": [],
        "max_output_tokens": 256,
        "timeout_ms": 1000,
    }
    values.update(overrides)
    return ModelCall(**values)  # type: ignore[arg-type]


async def test_answer_is_deterministic_and_simulated() -> None:
    provider = BuiltinLocalProvider()
    first, second = await provider.complete(call()), await provider.complete(call())
    assert first == second
    assert first.text == (
        "Simulated deterministic response; no model was called. "
        "Instructions 26b7e1df292e, input 8c856105106c."
    )
    assert (first.provider, first.simulated, first.stop_reason, first.tokens) == (
        "local",
        True,
        "end",
        Tokens(input_uncached=28, output=26),
    )
    assert "Taxi" not in (first.text or "")


async def test_first_turn_with_tools_calls_the_first_tool() -> None:
    result = await BuiltinLocalProvider().complete(call(tools=[TOOL]))
    (tool_call,) = result.tool_calls
    assert (tool_call.call_id, tool_call.name, tool_call.arguments) == (
        "call_69d1ab535a00dc78ad6c1dac",
        "catalog_search",
        {"query": '{"text": "Taxi receipt 12.50"}'},
    )
    assert (result.text, result.stop_reason, result.tokens) == (
        None,
        "tool_use",
        Tokens(input_uncached=135, output=16),
    )


async def test_answer_after_tool_results_summarizes_them() -> None:
    messages = [
        USER,
        {"role": "assistant", "text": None, "tool_calls": [{"call_id": "c1", "name": "x"}]},
        {"role": "tool", "tool_call_id": "c1", "text": '{"count": 0, "items": []}'},
    ]
    result = await BuiltinLocalProvider().complete(
        call(tools=[TOOL], messages=messages, model="sim-large")
    )
    assert result.text == (
        "Simulated sim-large response; no model was called. "
        'Instructions 26b7e1df292e, input 8c856105106c. Tool results (1): {"count": 0, "items": []}'
    )


async def test_output_is_capped_by_max_output_tokens() -> None:
    result = await BuiltinLocalProvider().complete(call(max_output_tokens=5))
    assert (result.text, result.stop_reason) == ("Simulated determinis", "max_tokens")


@pytest.mark.parametrize(("provider", "model"), [("local", "gpt-x"), ("openai", "deterministic")])
async def test_unknown_models_are_not_processed(provider: str, model: str) -> None:
    with pytest.raises(ModelFailure) as raised:
        await BuiltinLocalProvider().complete(call(provider=provider, model=model))
    assert (raised.value.code, raised.value.processed) == (ErrorCode.MODEL_NOT_CONFIGURED, False)


class Recorder:
    def __init__(self, label: str) -> None:
        self.label = label
        self.calls: list[str] = []

    async def complete(self, model_call: ModelCall) -> ModelResult:
        self.calls.append(model_call.provider)
        raise ModelFailure(ErrorCode.PROVIDER_UNAVAILABLE, processed=False, retryable=True)


async def test_routing_sends_only_live_providers_to_model_gateway() -> None:
    local, remote = Recorder("local"), Recorder("remote")
    router = RoutingGateway(local, remote)
    for provider in ("local", "openai", "anthropic"):
        with pytest.raises(ModelFailure):
            await router.complete(call(provider=provider))
    assert (local.calls, remote.calls) == (["local"], ["openai", "anthropic"])
