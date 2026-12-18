from agentos_auth import Auth, EntitlementClient, Principal
from agentos_service_kit import ApiError
from fastapi import APIRouter, Depends

from agentos_model_gateway.api.schemas import (
    CompletionIn,
    CompletionOut,
    OutputOut,
    ProviderOut,
    ProvidersOut,
    ToolCallModel,
    UsageOut,
)
from agentos_model_gateway.application.complete import Gateway
from agentos_model_gateway.config import ENTITLEMENT
from agentos_model_gateway.domain.models import (
    CompletionRequest,
    ErrorKind,
    Message,
    Outcome,
    ProviderError,
    ToolCall,
    ToolSpec,
)

CALLERS = frozenset({"runtime"})
NOT_PROCESSED = {"field": "provider.outcome", "issue": Outcome.NOT_PROCESSED.value}


def to_request(body: CompletionIn) -> CompletionRequest:
    return CompletionRequest(
        model=body.model,
        instructions=body.instructions,
        messages=tuple(
            Message(
                role=message.role,
                text=message.text,
                tool_calls=tuple(
                    ToolCall(call.call_id, call.name, call.arguments) for call in message.tool_calls
                ),
                tool_call_id=message.tool_call_id,
                is_error=message.is_error,
            )
            for message in body.messages
        ),
        tools=tuple(
            ToolSpec(tool.name, tool.description, tool.input_schema) for tool in body.tools
        ),
        max_output_tokens=body.max_output_tokens,
        timeout_seconds=body.timeout_ms / 1000,
    )


def provider_error(exc: ProviderError) -> ApiError:
    details = [
        {"field": "provider.error", "issue": exc.kind.value},
        {"field": "provider.outcome", "issue": exc.outcome.value},
        {"field": "provider.retryable", "issue": "true" if exc.retryable else "false"},
    ]
    if exc.provider_status is not None:
        details.append({"field": "provider.status", "issue": str(exc.provider_status)})
    if exc.provider_request_id:
        details.append({"field": "provider.request_id", "issue": exc.provider_request_id[:128]})
    details += [{"field": f"provider.{key}", "issue": value} for key, value in exc.details.items()]
    headers = (
        {"Retry-After": str(round(exc.retry_after_seconds))}
        if exc.retry_after_seconds is not None
        else None
    )
    if exc.kind is ErrorKind.NOT_CONFIGURED:
        return ApiError(
            422, "validation_failed", "This provider or model is not configured.", details
        )
    return ApiError(
        502,
        "dependency_unavailable",
        "The model provider did not complete the request.",
        details,
        headers,
    )


def build_router(auth: Auth, gateway: Gateway, entitlements: EntitlementClient) -> APIRouter:
    router = APIRouter(prefix="/internal/v1", tags=["internal"])
    runtime_only = auth.require_service(CALLERS)

    @router.post("/completions", response_model=CompletionOut)
    async def complete(body: CompletionIn, _: Principal = Depends(runtime_only)) -> CompletionOut:
        try:
            await entitlements.require(body.tenant_id, ENTITLEMENT)
        except ApiError as exc:
            raise ApiError(exc.status, exc.code, exc.message, [NOT_PROCESSED]) from exc
        try:
            result = await gateway.complete(
                body.provider, to_request(body), request_id=body.request_id
            )
        except ProviderError as exc:
            raise provider_error(exc) from exc
        completion = result.completion
        usage = completion.usage
        return CompletionOut(
            provider=completion.provider,
            model=completion.model,
            simulated=completion.simulated,
            output=OutputOut(
                text=completion.text,
                tool_calls=[
                    ToolCallModel(call_id=call.call_id, name=call.name, arguments=call.arguments)
                    for call in completion.tool_calls
                ],
            ),
            stop_reason=completion.stop_reason,
            usage=UsageOut(
                input_uncached=usage.input_uncached,
                cache_read=usage.cache_read,
                cache_write=usage.cache_write,
                output=usage.output,
                reasoning=usage.reasoning,
            )
            if usage
            else None,
            provider_request_id=completion.provider_request_id,
            latency_ms=result.latency_ms,
        )

    @router.get("/providers", response_model=ProvidersOut)
    async def providers(_: Principal = Depends(runtime_only)) -> ProvidersOut:
        return ProvidersOut(
            items=[
                ProviderOut(name=name, simulated=provider.simulated)
                for name, provider in sorted(gateway.providers.items())
            ]
        )

    return router
