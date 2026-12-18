"""Canonical form and digest of an immutable version snapshot."""

import hashlib
import json
from typing import Any

PUBLIC_FIELDS = (
    "model",
    "tools",
    "input_schema",
    "pricing_ref",
    "endpoint",
    "capabilities",
    "external_version",
)


def canonical_json(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def digest(snapshot: dict[str, Any]) -> str:
    return "sha256:" + hashlib.sha256(canonical_json(snapshot)).hexdigest()


def build_snapshot(
    *,
    instructions: str | None,
    model: dict[str, Any] | None,
    tools: list[str],
    input_schema: dict[str, Any] | None,
    pricing_ref: dict[str, Any] | None,
    endpoint: dict[str, Any] | None,
    capabilities: list[str],
    external_version: str | None,
) -> dict[str, Any]:
    return {
        "instructions": instructions,
        "model": model,
        "tools": list(tools),
        "input_schema": input_schema,
        "pricing_ref": pricing_ref,
        "endpoint": endpoint,
        "capabilities": list(capabilities),
        "external_version": external_version,
    }


def public_view(snapshot: dict[str, Any]) -> dict[str, Any]:
    """The snapshot without private instructions."""
    view = {name: snapshot.get(name) for name in PUBLIC_FIELDS}
    view["tools"] = list(view["tools"] or [])
    view["capabilities"] = list(view["capabilities"] or [])
    view["has_instructions"] = bool(snapshot.get("instructions"))
    return view
