from agentos_model_gateway.adapters.local import LocalProvider
from agentos_model_gateway.domain.models import (
    CompletionRequest,
    ErrorKind,
    Message,
    Outcome,
    ProviderError,
    ToolCall,
    ToolSpec,
    Usage,
)

SEARCH = ToolSpec(
    name="catalog_search",
    description="Search the synthetic catalog.",
    input_schema={
        "type": "object",
        "properties": {"query": {"type": "string", "maxLength": 100}},
        "required": ["query"],
    },
)
QUESTION = Message(role="user", text="List hardware.")


def request(**changes: object) -> CompletionRequest:
    base: dict[str, object] = {
        "model": "sim-small",
        "instructions": "Answer briefly.",
        "messages": (QUESTION,),
    }
    return CompletionRequest(**(base | changes))  # type: ignore[arg-type]


async def test_answer_is_simulated_deterministic_and_never_echoes_text() -> None:
    first = await LocalProvider().complete(request())
    second = await LocalProvider().complete(request())

    assert first == second
    assert first.simulated is True
    assert first.provider == "local"
    assert first.text == (
        "Simulated sim-small response; no model was called. "
        "Instructions e68562472088, input bf43e9a1bcfc."
    )
    assert first.stop_reason == "end"
    assert first.usage == Usage(input_uncached=8, cache_read=0, cache_write=0, output=25)


async def test_calls_first_tool_with_the_user_text_when_no_result_yet() -> None:
    completion = await LocalProvider().complete(request(tools=(SEARCH,)))

    assert completion.stop_reason == "tool_use"
    assert completion.text is None
    assert completion.tool_calls == (
        ToolCall(
            call_id=completion.tool_calls[0].call_id,
            name="catalog_search",
            arguments={"query": "List hardware."},
        ),
    )
    assert completion.tool_calls[0].call_id.startswith("call_")
    assert len(completion.tool_calls[0].call_id) == 29
    assert completion.usage == Usage(input_uncached=44, output=11)


async def test_summarises_tool_results_after_the_call() -> None:
    call = ToolCall(call_id="call_1", name="catalog_search", arguments={"query": "x"})
    messages = (
        QUESTION,
        Message(role="assistant", tool_calls=(call,)),
        Message(role="tool", tool_call_id="call_1", text='{"count": 2}'),
    )

    completion = await LocalProvider().complete(request(messages=messages, tools=(SEARCH,)))

    assert completion.stop_reason == "end"
    assert completion.text is not None
    assert completion.text.endswith(' Tool results (1): {"count": 2}')


async def test_large_model_differs_and_output_limit_truncates() -> None:
    large = await LocalProvider().complete(request(model="sim-large"))
    short = await LocalProvider().complete(request(max_output_tokens=5))

    assert large.text is not None and large.text.endswith(" Detailed mode.")
    assert short.text == "Simulated sim-small "
    assert short.stop_reason == "max_tokens"
    assert short.usage == Usage(input_uncached=8, output=5)


async def test_unknown_model_is_not_processed() -> None:
    provider = LocalProvider()
    try:
        await provider.complete(request(model="gpt-x"))
    except ProviderError as exc:
        assert (exc.kind, exc.outcome, exc.retryable) == (
            ErrorKind.NOT_FOUND,
            Outcome.NOT_PROCESSED,
            False,
        )
    else:
        raise AssertionError("expected ProviderError")
    assert [provider.supports(m) for m in ("deterministic", "sim-small", "sim-large", "gpt-x")] == [
        True,
        True,
        True,
        False,
    ]
