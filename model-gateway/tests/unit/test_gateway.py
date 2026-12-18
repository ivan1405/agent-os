import asyncio
import logging

import pytest

from agentos_model_gateway.adapters.local import LocalProvider
from agentos_model_gateway.application.complete import Gateway
from agentos_model_gateway.domain.models import (
    Completion,
    CompletionRequest,
    ErrorKind,
    Message,
    Outcome,
    ProviderError,
)

REQUEST = CompletionRequest(
    model="sim-small",
    instructions="SYNTHETIC-INSTRUCTIONS-7731",
    messages=(Message(role="user", text="SYNTHETIC-INPUT-9912"),),
    timeout_seconds=0.05,
)


class SlowProvider:
    name = "slow"
    simulated = True

    def __init__(self) -> None:
        self.calls = 0

    def supports(self, model: str) -> bool:
        return True

    async def complete(self, request: CompletionRequest) -> Completion:
        self.calls += 1
        await asyncio.sleep(1)
        raise AssertionError("unreachable")


async def test_timeout_is_uncertain_and_not_retried() -> None:
    slow = SlowProvider()

    with pytest.raises(ProviderError) as caught:
        await Gateway({"slow": slow}).complete("slow", REQUEST, request_id="run_1:step_1")

    assert (caught.value.kind, caught.value.outcome) == (ErrorKind.TIMEOUT, Outcome.UNKNOWN)
    assert slow.calls == 1


async def test_unconfigured_provider_or_model_is_rejected_before_any_call() -> None:
    gateway = Gateway({"local": LocalProvider()})

    for provider, model in (("openai", "sim-small"), ("local", "gpt-x")):
        with pytest.raises(ProviderError) as caught:
            await gateway.complete(
                provider,
                REQUEST.__class__(model=model, instructions="", messages=REQUEST.messages),
                request_id="r",
            )
        assert (caught.value.kind, caught.value.outcome) == (
            ErrorKind.NOT_CONFIGURED,
            Outcome.NOT_PROCESSED,
        )


async def test_logs_carry_metadata_but_never_prompts_or_outputs(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="agentos.model_gateway")

    result = await Gateway({"local": LocalProvider()}).complete(
        "local", REQUEST, request_id="run_1:step_1"
    )

    record = caplog.records[-1]
    assert record.getMessage() == "completion served"
    fields = record.__dict__["fields"]
    assert {key: fields[key] for key in ("request_id", "provider", "model", "simulated")} == {
        "request_id": "run_1:step_1",
        "provider": "local",
        "model": "sim-small",
        "simulated": True,
    }
    dump = repr([r.__dict__ for r in caplog.records])
    assert result.completion.text is not None
    for secret in ("SYNTHETIC-INSTRUCTIONS-7731", "SYNTHETIC-INPUT-9912", result.completion.text):
        assert secret not in dump
