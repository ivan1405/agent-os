import hashlib
import time
from collections import deque
from collections.abc import Callable


class LoginLimiter:
    """Counts failed sign-ins per account (hashed) within a sliding window, in process memory."""

    def __init__(
        self,
        attempts: int,
        window_seconds: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._attempts = attempts
        self._window = window_seconds
        self._clock = clock
        self._failures: dict[str, deque[float]] = {}

    @staticmethod
    def _key(email: str) -> str:
        return hashlib.sha256(email.encode()).hexdigest()

    def _recent(self, key: str) -> deque[float]:
        failures = self._failures.setdefault(key, deque())
        cutoff = self._clock() - self._window
        while failures and failures[0] <= cutoff:
            failures.popleft()
        return failures

    def retry_after(self, email: str) -> int | None:
        failures = self._recent(self._key(email))
        if len(failures) < self._attempts:
            return None
        return max(1, int(failures[0] + self._window - self._clock()) + 1)

    def failed(self, email: str) -> None:
        self._recent(self._key(email)).append(self._clock())

    def succeeded(self, email: str) -> None:
        self._failures.pop(self._key(email), None)
