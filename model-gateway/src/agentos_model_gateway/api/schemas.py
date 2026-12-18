from typing import Annotated, Any, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

ToolName = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,64}$")]


class ToolCallModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    call_id: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    name: ToolName
    arguments: dict[str, Any]


class MessageModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant", "tool"]
    text: Annotated[str | None, Field(max_length=200_000)] = None
    tool_calls: Annotated[list[ToolCallModel], Field(max_length=16)] = []
    tool_call_id: Annotated[str | None, StringConstraints(min_length=1, max_length=128)] = None
    is_error: bool = False

    @model_validator(mode="after")
    def _shape(self) -> Self:
        if self.role == "user" and (not self.text or self.tool_calls or self.tool_call_id):
            raise ValueError("user messages carry text only")
        if self.role == "assistant" and (self.tool_call_id or not (self.text or self.tool_calls)):
            raise ValueError("assistant messages carry text and/or tool calls")
        if self.role == "tool" and (not self.tool_call_id or self.tool_calls):
            raise ValueError("tool messages carry a tool_call_id and a result text")
        return self


class ToolSpecModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: ToolName
    description: Annotated[str, Field(max_length=1024)]
    input_schema: dict[str, Any]


class CompletionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tenant_id: UUID
    request_id: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9._:-]{1,200}$")]
    provider: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9-]{0,31}$")]
    model: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9._:/-]{1,100}$")]
    instructions: Annotated[str, Field(max_length=100_000)]
    messages: Annotated[list[MessageModel], Field(min_length=1, max_length=64)]
    tools: Annotated[list[ToolSpecModel], Field(max_length=16)] = []
    max_output_tokens: Annotated[int, Field(ge=1, le=32_768)] = 1024
    timeout_ms: Annotated[int, Field(ge=100, le=600_000)] = 60_000


class UsageOut(BaseModel):
    input_uncached: int | None
    cache_read: int | None
    cache_write: int | None
    output: int | None
    reasoning: int | None


class OutputOut(BaseModel):
    text: str | None
    tool_calls: list[ToolCallModel]


class CompletionOut(BaseModel):
    provider: str
    model: str
    simulated: bool
    output: OutputOut
    stop_reason: Literal["end", "tool_use", "max_tokens", "refusal", "other"]
    usage: UsageOut | None
    provider_request_id: str | None
    latency_ms: int


class ProviderOut(BaseModel):
    name: str
    simulated: bool


class ProvidersOut(BaseModel):
    items: list[ProviderOut]
