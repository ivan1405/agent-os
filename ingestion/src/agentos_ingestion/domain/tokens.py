"""Token categories. `None` means the source did not report a category; it is never zero."""

from dataclasses import dataclass
from typing import Any

REQUIRED_CATEGORIES = ("input_uncached", "cache_read", "cache_write", "output")


class InvalidUsageError(ValueError):
    """A reported counter is negative, fractional or not a number."""


def counter(value: Any) -> int | None:
    """Read one counter: absent or null is missing; ints and numeric strings are accepted."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise InvalidUsageError("boolean counter")
    if isinstance(value, int):
        number = value
    elif isinstance(value, str) and value.strip().isdigit():
        number = int(value.strip())
    elif isinstance(value, float) and value.is_integer():
        number = int(value)
    else:
        raise InvalidUsageError("counter is not a whole number")
    if number < 0:
        raise InvalidUsageError("negative counter")
    return number


@dataclass(frozen=True, slots=True)
class TokenCounts:
    """Non-overlapping categories. `reasoning` is a subset of `output` when present."""

    input_uncached: int | None
    cache_read: int | None
    cache_write: int | None
    output: int | None
    reasoning: int | None = None

    @property
    def missing(self) -> list[str]:
        return [name for name in REQUIRED_CATEGORIES if getattr(self, name) is None]

    @property
    def complete(self) -> bool:
        return not self.missing

    @property
    def reported(self) -> bool:
        return any(
            value is not None
            for value in (
                self.input_uncached,
                self.cache_read,
                self.cache_write,
                self.output,
                self.reasoning,
            )
        )

    def event_payload(self) -> dict[str, int]:
        """The usage.recorded.v1 `tokens` object. Only valid for complete counts."""
        if not self.complete:
            raise ValueError("incomplete token counts cannot be published")
        payload = {
            "input_uncached": self.input_uncached or 0,
            "cache_read": self.cache_read or 0,
            "cache_write": self.cache_write or 0,
            "output": self.output or 0,
        }
        if self.reasoning is not None:
            payload["reasoning"] = self.reasoning
        return payload


def split_inclusive_input(
    inclusive_input: int | None, cache_read: int | None, cache_write: int | None
) -> int | None:
    """Uncached input from an input total that already includes cache reads and writes.

    The split is unknown (None) when the total or the cache-read part is missing.
    """
    if inclusive_input is None or cache_read is None:
        return None
    return max(inclusive_input - cache_read - (cache_write or 0), 0)
