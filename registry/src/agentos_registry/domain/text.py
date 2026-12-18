"""Handling of untrusted external text: plain text only, bounded, no control or bidi characters."""

import re
import unicodedata
from urllib.parse import urlsplit

_INVISIBLE = re.compile("[\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]")
_MARKUP = re.compile(r"<[^<>]{0,200}>")
_SPACES = re.compile(r"[ \t\r\f\v]+")
_BLANK_LINES = re.compile(r"\n{3,}")
_INSTRUCTION_LIKE = re.compile(
    r"(ignore|disregard|forget)\s+(all\s+|any\s+)?(previous|prior|above)\s+(instructions|prompts?)"
    r"|system\s+prompt|you\s+are\s+now\b|act\s+as\s+(an?\s+)?(admin|administrator|root)",
    re.IGNORECASE,
)
_TAG_CHARS = re.compile(r"[^a-z0-9-]+")


def clean_text(value: str, max_length: int, *, multiline: bool = False) -> tuple[str, list[str]]:
    """Return sanitized plain text and the issues found (markup_removed, truncated, ...)."""
    issues: list[str] = []
    text = unicodedata.normalize("NFKC", value)
    stripped = _INVISIBLE.sub("", text)
    if stripped != text:
        issues.append("invisible_characters_removed")
    text = stripped
    without_markup = _MARKUP.sub(" ", text)
    if without_markup != text:
        issues.append("markup_removed")
    text = without_markup
    allowed = {"\n"} if multiline else set()
    cleaned = "".join(
        ch if ch in allowed or unicodedata.category(ch)[0] != "C" else " " for ch in text
    )
    if not multiline:
        cleaned = cleaned.replace("\n", " ")
    cleaned = "\n".join(_SPACES.sub(" ", line).strip() for line in cleaned.split("\n"))
    cleaned = _BLANK_LINES.sub("\n\n", cleaned).strip()
    if _INSTRUCTION_LIKE.search(cleaned):
        issues.append("instruction_like_text")
    if len(cleaned) > max_length:
        cleaned = cleaned[:max_length].rstrip()
        issues.append("truncated")
    return cleaned, issues


def to_tag(value: str) -> str | None:
    tag = _TAG_CHARS.sub("-", unicodedata.normalize("NFKC", value).lower()).strip("-")[:40]
    tag = tag.strip("-")
    return tag or None


def http_url_issue(value: str) -> str | None:
    """None when `value` is an absolute http(s) URL without embedded credentials."""
    try:
        parts = urlsplit(value)
    except ValueError:
        return "must be a valid URL"
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return "must be an absolute http or https URL"
    if parts.username or parts.password:
        return "must not contain credentials"
    if any(ch.isspace() for ch in value):
        return "must not contain whitespace"
    return None
