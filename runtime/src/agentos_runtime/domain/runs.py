"""Run lifecycle vocabulary. No I/O."""

import uuid
from dataclasses import dataclass
from enum import StrEnum


class RunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TIMED_OUT = "timed_out"

    @property
    def terminal(self) -> bool:
        return self not in (RunStatus.QUEUED, RunStatus.RUNNING)


class RunMode(StrEnum):
    PLAYGROUND = "playground"
    API = "api"
    MCP = "mcp"
    EVALUATION = "evaluation"


class ErrorCode(StrEnum):
    PROVIDER_REJECTED = "provider_rejected"
    PROVIDER_UNAVAILABLE = "provider_unavailable"
    PROVIDER_RATE_LIMITED = "provider_rate_limited"
    PROVIDER_OUTCOME_UNKNOWN = "provider_outcome_unknown"
    MODEL_NOT_CONFIGURED = "model_not_configured"
    TOOL_FAILED = "tool_failed"
    TOOL_NOT_PERMITTED = "tool_not_permitted"
    LIMIT_EXCEEDED = "limit_exceeded"
    TIMED_OUT = "timed_out"
    CANCELLED = "cancelled"
    LICENSE_REVOKED = "license_revoked"
    ACCESS_DENIED = "access_denied"
    DEPENDENCY_UNAVAILABLE = "dependency_unavailable"
    INTERNAL_ERROR = "internal_error"


_MESSAGES = {
    ErrorCode.PROVIDER_REJECTED: "The model provider rejected the request.",
    ErrorCode.PROVIDER_UNAVAILABLE: "The model provider was unavailable; it did not process the request.",
    ErrorCode.PROVIDER_RATE_LIMITED: "The model provider rate-limited the request; it was not processed.",
    ErrorCode.PROVIDER_OUTCOME_UNKNOWN: "The model provider may have processed the request; it was not retried.",
    ErrorCode.MODEL_NOT_CONFIGURED: "The model chosen by this version is not configured.",
    ErrorCode.TOOL_FAILED: "A built-in tool failed.",
    ErrorCode.TOOL_NOT_PERMITTED: "The model asked for a tool this version does not approve.",
    ErrorCode.LIMIT_EXCEEDED: "The run exceeded its step or tool-call limit.",
    ErrorCode.TIMED_OUT: "The run exceeded its time limit.",
    ErrorCode.CANCELLED: "The run was cancelled.",
    ErrorCode.LICENSE_REVOKED: "This workspace no longer has an active runtime license.",
    ErrorCode.ACCESS_DENIED: "Access to this agent version was withdrawn before the run started.",
    ErrorCode.DEPENDENCY_UNAVAILABLE: "A required service was unavailable; nothing was executed.",
    ErrorCode.INTERNAL_ERROR: "The run failed unexpectedly.",
}


@dataclass(frozen=True, slots=True)
class RunError:
    code: ErrorCode
    retryable: bool = False

    @property
    def message(self) -> str:
        return _MESSAGES[self.code]


def new_run_id() -> str:
    return f"run_{uuid.uuid4().hex}"


def usage_id_for(run_id: str, seq: int) -> str:
    return f"native:{run_id}:step_{seq}"
