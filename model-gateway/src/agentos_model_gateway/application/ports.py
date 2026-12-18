from typing import Protocol

from agentos_model_gateway.domain.models import Completion, CompletionRequest


class Provider(Protocol):
    """An inference backend. Implementations raise ProviderError for every failure."""

    @property
    def name(self) -> str: ...

    @property
    def simulated(self) -> bool: ...

    def supports(self, model: str) -> bool: ...

    async def complete(self, request: CompletionRequest) -> Completion: ...
