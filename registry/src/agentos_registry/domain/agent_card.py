"""Validate an uploaded A2A Agent Card and extract a sanitized registration proposal.

Accepts A2A 1.0 cards (`supportedInterfaces`) and 0.2/0.3 cards (`url`, `preferredTransport`,
`protocolVersion`). Every text value is untrusted: it is sanitized, bounded and reported in
warnings. The raw document is never stored or returned.
"""

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from agentos_registry.domain.text import clean_text, http_url_issue, to_tag

MAX_CARD_BYTES = 64 * 1024
MAX_SKILLS = 50
MAX_CAPABILITIES = 50
MAX_TAGS = 20
_REQUIRED = (
    "name",
    "description",
    "version",
    "capabilities",
    "defaultInputModes",
    "defaultOutputModes",
    "skills",
)


class CardValidationError(ValueError):
    def __init__(self, details: list[dict[str, str]]) -> None:
        super().__init__("invalid agent card")
        self.details = details


@dataclass(frozen=True, slots=True)
class ParsedCard:
    digest: str
    proposal: dict[str, Any]
    warnings: list[dict[str, str]]


class _Collector:
    def __init__(self) -> None:
        self.errors: list[dict[str, str]] = []
        self.warnings: list[dict[str, str]] = []

    def error(self, field: str, issue: str) -> None:
        self.errors.append({"field": field, "issue": issue})

    def text(self, field: str, value: Any, max_length: int, *, multiline: bool = False) -> str:
        if not isinstance(value, str):
            self.error(field, "must be a string")
            return ""
        cleaned, issues = clean_text(value, max_length, multiline=multiline)
        self.warnings += [{"field": field, "issue": issue} for issue in issues]
        return cleaned

    def url(self, field: str, value: Any, *, required: bool) -> str | None:
        if value is None and not required:
            return None
        if not isinstance(value, str) or len(value) > 500:
            self.error(field, "must be a URL of at most 500 characters")
            return None
        issue = http_url_issue(value)
        if issue:
            if required:
                self.error(field, issue)
            else:
                self.warnings.append({"field": field, "issue": "ignored: " + issue})
            return None
        return value


def _decode(raw: bytes) -> dict[str, Any]:
    if len(raw) > MAX_CARD_BYTES:
        raise CardValidationError([{"field": "file", "issue": "must be at most 64 KiB"}])
    try:
        document = json.loads(raw.decode("utf-8"), parse_constant=_reject_constant)
    except (UnicodeDecodeError, ValueError) as exc:
        raise CardValidationError(
            [{"field": "file", "issue": "must be a UTF-8 JSON document"}]
        ) from exc
    if not isinstance(document, dict):
        raise CardValidationError([{"field": "file", "issue": "must be a JSON object"}])
    return document


def _reject_constant(name: str) -> Any:
    raise ValueError(f"unsupported constant {name}")


def _endpoint(card: dict[str, Any], out: _Collector) -> dict[str, Any] | None:
    interfaces = card.get("supportedInterfaces")
    if interfaces is not None:
        if not isinstance(interfaces, list) or not interfaces:
            out.error("supportedInterfaces", "must be a non-empty array")
            return None
        first = interfaces[0]
        if not isinstance(first, dict):
            out.error("supportedInterfaces.0", "must be an object")
            return None
        url = out.url("supportedInterfaces.0.url", first.get("url"), required=True)
        binding = first.get("protocolBinding", first.get("transport"))
        version = first.get("protocolVersion", card.get("protocolVersion"))
        if len(interfaces) > 1:
            out.warnings.append(
                {"field": "supportedInterfaces", "issue": "only the first interface is used"}
            )
    elif "url" in card:
        url = out.url("url", card.get("url"), required=True)
        binding = card.get("preferredTransport", "JSONRPC")
        version = card.get("protocolVersion")
    else:
        out.error("supportedInterfaces", "a non-empty supportedInterfaces or a url is required")
        return None
    if url is None:
        return None
    return {
        "url": url,
        "protocol": "a2a",
        "protocol_binding": out.text("protocolBinding", binding, 40)
        if isinstance(binding, str)
        else None,
        "protocol_version": out.text("protocolVersion", version, 20)
        if isinstance(version, str)
        else None,
    }


def _modes(card: dict[str, Any], field: str, out: _Collector) -> None:
    value = card.get(field)
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        out.error(field, "must be an array of strings")


def _skills(card: dict[str, Any], out: _Collector) -> list[dict[str, Any]]:
    raw = card.get("skills")
    if not isinstance(raw, list):
        out.error("skills", "must be an array")
        return []
    if len(raw) > MAX_SKILLS:
        out.warnings.append(
            {"field": "skills", "issue": f"only the first {MAX_SKILLS} skills are kept"}
        )
    skills: list[dict[str, Any]] = []
    for index, item in enumerate(raw[:MAX_SKILLS]):
        prefix = f"skills.{index}"
        if not isinstance(item, dict):
            out.error(prefix, "must be an object")
            continue
        for required in ("id", "name", "description", "tags"):
            if required not in item:
                out.error(f"{prefix}.{required}", "is required")
        tags = item.get("tags", [])
        if not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags):
            out.error(f"{prefix}.tags", "must be an array of strings")
            tags = []
        skills.append(
            {
                "id": out.text(f"{prefix}.id", item.get("id", ""), 80),
                "name": out.text(f"{prefix}.name", item.get("name", ""), 60),
                "description": out.text(f"{prefix}.description", item.get("description", ""), 500),
                "tags": [out.text(f"{prefix}.tags", tag, 40) for tag in tags[:MAX_TAGS]],
            }
        )
    return skills


def _unique(values: list[str], limit: int) -> list[str]:
    seen: list[str] = []
    for value in values:
        if value and value not in seen:
            seen.append(value)
    return seen[:limit]


def parse_agent_card(raw: bytes) -> ParsedCard:
    card = _decode(raw)
    out = _Collector()
    for field in _REQUIRED:
        if field not in card:
            out.error(field, "is required")
    name = out.text("name", card.get("name", ""), 120)
    if "name" in card and not name:
        out.error("name", "must not be empty")
    description = out.text("description", card.get("description", ""), 2000, multiline=True)
    external_version = out.text("version", card.get("version", ""), 40)
    capabilities_object = card.get("capabilities", {})
    if not isinstance(capabilities_object, dict):
        out.error("capabilities", "must be an object")
        capabilities_object = {}
    _modes(card, "defaultInputModes", out)
    _modes(card, "defaultOutputModes", out)
    endpoint = _endpoint(card, out)
    skills = _skills(card, out)

    provider_name: str | None = None
    provider_url: str | None = None
    provider = card.get("provider")
    if isinstance(provider, dict):
        if "organization" in provider:
            provider_name = out.text("provider.organization", provider["organization"], 120) or None
        provider_url = out.url("provider.url", provider.get("url"), required=False)
    documentation_url = out.url("documentationUrl", card.get("documentationUrl"), required=False)

    schemes = card.get("securitySchemes")
    security_schemes = (
        _unique([out.text("securitySchemes", key, 60) for key in schemes], 20)
        if isinstance(schemes, dict)
        else []
    )
    if out.errors:
        raise CardValidationError(out.errors)

    capabilities = _unique([skill["name"] for skill in skills], MAX_CAPABILITIES)
    tags = _unique(
        [tag for skill in skills for raw_tag in skill["tags"] if (tag := to_tag(raw_tag))], MAX_TAGS
    )
    proposal: dict[str, Any] = {
        "name": name,
        "description": description,
        "provider": provider_name,
        "provider_url": provider_url,
        "documentation_url": documentation_url,
        "endpoint": endpoint,
        "external_version": external_version,
        "capabilities": capabilities,
        "tags": tags,
        "skills": skills,
        "streaming": capabilities_object.get("streaming") is True,
        "security_schemes": security_schemes,
    }
    return ParsedCard(
        digest="sha256:" + hashlib.sha256(raw).hexdigest(),
        proposal=proposal,
        warnings=_dedupe_warnings(out.warnings),
    )


def _dedupe_warnings(warnings: list[dict[str, str]]) -> list[dict[str, str]]:
    unique: list[dict[str, str]] = []
    for warning in warnings:
        if warning not in unique:
            unique.append(warning)
    return unique
