"""Draft content rules: what a draft may hold when saved, what it needs to be published, and
the request bodies the registry receives. Pure functions without I/O."""

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

FIELDS = (
    "name",
    "description",
    "instructions",
    "model",
    "tools",
    "input_schema",
    "test_inputs",
    "visibility",
)
LOCAL_MODELS = ("deterministic", "sim-small", "sim-large")
PARAMETER_RANGES: dict[str, tuple[float, float]] = {
    "temperature": (0, 2),
    "max_output_tokens": (1, 32768),
    "timeout_ms": (100, 600_000),
}
INTEGER_PARAMETERS = frozenset({"max_output_tokens", "timeout_ms"})
MAX_SCHEMA_BYTES = 32 * 1024
MODEL_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,119}$")
CREDENTIAL_VALUES = tuple(
    re.compile(pattern)
    for pattern in (
        r"\bsk-[A-Za-z0-9_-]{16,}",
        r"\bAKIA[0-9A-Z]{16}\b",
        r"\bgh[pousr]_[A-Za-z0-9]{30,}",
        r"\bgithub_pat_[A-Za-z0-9_]{30,}",
        r"\bxox[abposr]-[A-Za-z0-9-]{10,}",
        r"\bAIza[0-9A-Za-z_-]{35}",
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
        r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}",
        r"(?i)\bbearer\s+[A-Za-z0-9._~+/-]{20,}",
        r"(?i)\b(?:api[_-]?key|client[_-]?secret|secret|password|passwd|access[_-]?token)"
        r"[\"']?\s*[:=]\s*[\"']?[^\s\"']{8,}",
    )
)
CREDENTIAL_NAME = re.compile(
    r"(?i)(?:^|[_-])(?:api[_-]?key|secret|password|passwd|token|credentials?|authorization"
    r"|bearer|private[_-]?key)(?:$|[_-])"
)


@dataclass(frozen=True, slots=True)
class Problem:
    field: str
    issue: str

    def as_dict(self) -> dict[str, str]:
        return {"field": self.field, "issue": self.issue}


@dataclass(frozen=True, slots=True)
class Catalog:
    """What drafts may choose: configured providers and approved built-in tools."""

    providers: tuple[str, ...]
    tools: tuple[str, ...]


def _walk(node: Any, path: str) -> Iterator[tuple[str, Any]]:
    yield path, node
    if isinstance(node, dict):
        for key, value in node.items():
            child = f"{path}.{key}" if path else str(key)
            yield child, str(key)
            yield from _walk(value, child)
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from _walk(value, f"{path}[{index}]")


def credential_problems(content: dict[str, Any]) -> list[Problem]:
    """Fields holding something that looks like a credential. Values are never echoed."""
    found: dict[str, Problem] = {}
    for path, value in _walk(content, ""):
        if isinstance(value, str) and any(p.search(value) for p in CREDENTIAL_VALUES):
            found.setdefault(path, Problem(path, "credential_not_allowed"))
    model = content.get("model")
    parameters = model.get("parameters") if isinstance(model, dict) else None
    for name in parameters or {}:
        if CREDENTIAL_NAME.search(name):
            path = f"model.parameters.{name}"
            found.setdefault(path, Problem(path, "credential_not_allowed"))
    return list(found.values())


def save_problems(content: dict[str, Any]) -> list[Problem]:
    """Problems that block saving: credentials are never stored, oversized schemas never kept."""
    problems = credential_problems(content)
    schema = content.get("input_schema")
    if schema is not None and len(canonical(schema)) > MAX_SCHEMA_BYTES:
        problems.append(Problem("input_schema", "too_large"))
    return problems


def publish_problems(content: dict[str, Any], catalog: Catalog) -> list[Problem]:
    """Everything that blocks publishing; an empty list means the draft is valid."""
    problems = [
        Problem(name, "required")
        for name in ("name", "description", "instructions")
        if not str(content.get(name) or "").strip()
    ]
    problems += _model_problems(content.get("model"), catalog)
    tools = list(content.get("tools") or [])
    problems += [
        Problem(f"tools[{index}]", "tool_not_approved")
        for index, tool in enumerate(tools)
        if tool not in catalog.tools
    ]
    if len(set(tools)) != len(tools):
        problems.append(Problem("tools", "duplicate"))
    problems += _schema_problems(
        content.get("input_schema"), list(content.get("test_inputs") or [])
    )
    return problems + save_problems(content)


def _model_problems(model: Any, catalog: Catalog) -> list[Problem]:
    if not isinstance(model, dict):
        return [Problem("model", "required")]
    problems: list[Problem] = []
    provider, name = model.get("provider"), str(model.get("model") or "")
    if provider not in catalog.providers:
        problems.append(Problem("model.provider", "unsupported_provider"))
    elif provider == "local" and name not in LOCAL_MODELS:
        problems.append(Problem("model.model", "unknown_model"))
    elif not MODEL_NAME.fullmatch(name):
        problems.append(Problem("model.model", "invalid"))
    for key, value in (model.get("parameters") or {}).items():
        bounds = PARAMETER_RANGES.get(key)
        field = f"model.parameters.{key}"
        if bounds is None:
            problems.append(Problem(field, "unknown_parameter"))
        elif (
            isinstance(value, bool)
            or not isinstance(value, int | float)
            or (key in INTEGER_PARAMETERS and not isinstance(value, int))
            or not bounds[0] <= value <= bounds[1]
        ):
            problems.append(Problem(field, "out_of_range"))
    return problems


def _schema_problems(schema: Any, samples: list[Any]) -> list[Problem]:
    if schema is None:
        return [Problem("input_schema", "required")]
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError:
        return [Problem("input_schema", "invalid_schema")]
    if schema.get("type") != "object":
        return [Problem("input_schema.type", "must_be_object")]
    validator = Draft202012Validator(schema)
    return [
        Problem(f"test_inputs[{index}]", "does_not_match_input_schema")
        for index, sample in enumerate(samples)
        if next(iter(validator.iter_errors(sample)), None) is not None
    ]


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def registration_body(tenant_id: UUID, user_id: UUID, content: dict[str, Any]) -> dict[str, Any]:
    """`NativeAgentCreate` of the registry contract."""
    return {
        "tenant_id": str(tenant_id),
        "owner_id": str(user_id),
        "created_by": str(user_id),
        "name": content["name"],
        "description": content["description"],
        "tags": [],
        "capabilities": [],
        "visibility": content["visibility"],
    }


def version_body(
    tenant_id: UUID,
    user_id: UUID,
    role: str,
    draft_id: UUID,
    revision: int,
    content: dict[str, Any],
) -> dict[str, Any]:
    """`NativeVersionCreate` of the registry contract: the immutable snapshot."""
    model = content["model"]
    return {
        "tenant_id": str(tenant_id),
        "published_by": str(user_id),
        "published_by_role": role,
        "snapshot": {
            "instructions": content["instructions"],
            "model": {
                "provider": model["provider"],
                "name": model["model"],
                "parameters": dict(model.get("parameters") or {}),
            },
            "tools": list(content["tools"]),
            "input_schema": content["input_schema"],
            "pricing_ref": None,
            "capabilities": [],
        },
        "source_ref": {"draft_id": str(draft_id), "draft_revision": revision},
    }


def etag(revision: int) -> str:
    return f'"{revision}"'


def parse_if_match(header: str) -> frozenset[int] | None:
    """Revisions an If-Match header accepts; None for `*`. Weak tags never match (RFC 9110)."""
    accepted: set[int] = set()
    for raw in header.split(","):
        tag = raw.strip()
        if tag == "*":
            return None
        if len(tag) >= 3 and tag[0] == tag[-1] == '"' and tag[1:-1].isdigit():
            accepted.add(int(tag[1:-1]))
    return frozenset(accepted)
