import asyncio
import logging
import time
from collections.abc import Mapping
from dataclasses import dataclass

from agentos_model_gateway.application.ports import Provider
from agentos_model_gateway.domain.models import (
    Completion,
    CompletionRequest,
    ErrorKind,
    Outcome,
    ProviderError,
)

_log = logging.getLogger("agentos.model_gateway")


@dataclass(frozen=True, slots=True)
class TimedCompletion:
    completion: Completion
    latency_ms: int


class Gateway:
    """Routes a request to one configured provider. Never retries: the caller decides."""

    def __init__(self, providers: Mapping[str, Provider]) -> None:
        self._providers = dict(providers)

    @property
    def providers(self) -> Mapping[str, Provider]:
        return self._providers

    async def complete(
        self, provider_name: str, request: CompletionRequest, *, request_id: str
    ) -> TimedCompletion:
        provider = self._providers.get(provider_name)
        if provider is None or not provider.supports(request.model):
            raise ProviderError(ErrorKind.NOT_CONFIGURED, Outcome.NOT_PROCESSED, provider_name)
        started = time.perf_counter()
        fields: dict[str, object] = {
            "request_id": request_id,
            "provider": provider_name,
            "model": request.model,
        }
        try:
            completion = await asyncio.wait_for(
                provider.complete(request), timeout=request.timeout_seconds
            )
        except TimeoutError:
            _log.warning("completion timed out", extra={"fields": fields})
            raise ProviderError(ErrorKind.TIMEOUT, Outcome.UNKNOWN, provider_name) from None
        except ProviderError as exc:
            fields |= {
                "error": exc.kind.value,
                "outcome": exc.outcome.value,
                "provider_status": exc.provider_status,
                "provider_request_id": exc.provider_request_id,
            }
            _log.warning("completion failed", extra={"fields": fields})
            raise
        latency_ms = round((time.perf_counter() - started) * 1000)
        usage = completion.usage
        fields |= {
            "latency_ms": latency_ms,
            "stop_reason": completion.stop_reason,
            "tool_calls": len(completion.tool_calls),
            "simulated": completion.simulated,
            "input_tokens": usage.input_uncached if usage else None,
            "output_tokens": usage.output if usage else None,
        }
        _log.info("completion served", extra={"fields": fields})
        return TimedCompletion(completion, latency_ms)
