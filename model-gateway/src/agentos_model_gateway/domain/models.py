"""Provider-neutral inference types. No I/O."""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Literal

Role = Literal["user", "assistant", "tool"]
StopReason = Literal["end", "tool_use", "max_tokens", "refusal", "other"]


@dataclass(frozen=True, slots=True)
class ToolSpec:
    name: str
    description: str
    input_schema: dict[str, Any]


@dataclass(frozen=True, slots=True)
class ToolCall:
    call_id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True, slots=True)
class Message:
    """One conversation turn. `tool` messages carry the result of an earlier tool call."""

    role: Role
    text: str | None = None
    tool_calls: tuple[ToolCall, ...] = ()
    tool_call_id: str | None = None
    is_error: bool = False


@dataclass(frozen=True, slots=True)
class CompletionRequest:
    model: str
    instructions: str
    messages: tuple[Message, ...]
    tools: tuple[ToolSpec, ...] = ()
    max_output_tokens: int = 1024
    timeout_seconds: float = 60.0


@dataclass(frozen=True, slots=True)
class Usage:
    """Token counts in the categories of usage.recorded.v1. `reasoning` is a subset of `output`.
    None means the provider did not report the category; it is never a stand-in for zero."""

    input_uncached: int | None
    cache_read: int | None = 0
    cache_write: int | None = 0
    output: int | None = 0
    reasoning: int | None = None


@dataclass(frozen=True, slots=True)
class Completion:
    provider: str
    model: str
    simulated: bool
    text: str | None
    tool_calls: tuple[ToolCall, ...]
    stop_reason: StopReason
    usage: Usage | None
    provider_request_id: str | None = None


class Outcome(StrEnum):
    """Whether the provider may have produced (and billed) a completion."""

    NOT_PROCESSED = "not_processed"
    UNKNOWN = "unknown"


class ErrorKind(StrEnum):
    NOT_CONFIGURED = "not_configured"
    INVALID_REQUEST = "invalid_request"
    AUTHENTICATION = "authentication"
    PERMISSION = "permission"
    BILLING = "billing"
    NOT_FOUND = "not_found"
    REQUEST_TOO_LARGE = "request_too_large"
    RATE_LIMITED = "rate_limited"
    OVERLOADED = "overloaded"
    SERVER_ERROR = "server_error"
    TIMEOUT = "timeout"
    CONNECTION = "connection"
    INVALID_RESPONSE = "invalid_response"


_TRANSIENT = frozenset({ErrorKind.RATE_LIMITED, ErrorKind.OVERLOADED, ErrorKind.CONNECTION})


@dataclass
class ProviderError(Exception):
    """A normalized provider failure. Never carries prompts, outputs or provider messages."""

    kind: ErrorKind
    outcome: Outcome
    provider: str
    provider_status: int | None = None
    provider_request_id: str | None = None
    retry_after_seconds: float | None = None
    provider_allows_retry: bool = True
    details: dict[str, str] = field(default_factory=dict)

    def __str__(self) -> str:
        return f"{self.provider} {self.kind.value} ({self.outcome.value})"

    @property
    def retryable(self) -> bool:
        """True only when the provider certainly did not process the request."""
        return (
            self.outcome is Outcome.NOT_PROCESSED
            and self.kind in _TRANSIENT
            and self.provider_allows_retry
        )
