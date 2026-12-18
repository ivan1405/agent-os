import hashlib
import time
from collections import deque
from collections.abc import Callable

_SWEEP_FLOOR = 1024


class LoginLimiter:
    """Budgets sign-in attempts per account (hashed) within a sliding window, in process memory.

    An attempt is reserved before the password is checked, so concurrent guesses share one
    budget, and a successful sign-in clears it. Accounts without an attempt inside the window
    are dropped, so memory follows recent traffic only.
    """

    def __init__(
        self,
        attempts: int,
        window_seconds: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._attempts = attempts
        self._window = window_seconds
        self._clock = clock
        self._log: dict[str, deque[float]] = {}
        self._sweep_at = _SWEEP_FLOOR

    def __len__(self) -> int:
        return len(self._log)

    @staticmethod
    def _key(email: str) -> str:
        return hashlib.sha256(email.encode()).hexdigest()

    def acquire(self, email: str) -> int | None:
        """Reserves one attempt, or returns the seconds to wait when the budget is spent."""
        now = self._clock()
        key = self._key(email)
        recent = self._log.get(key)
        if recent is None:
            if len(self._log) >= self._sweep_at:
                self._sweep(now)
            recent = self._log[key] = deque()
        cutoff = now - self._window
        while recent and recent[0] <= cutoff:
            recent.popleft()
        if len(recent) >= self._attempts:
            return max(1, int(recent[0] + self._window - now) + 1)
        recent.append(now)
        return None

    def succeeded(self, email: str) -> None:
        self._log.pop(self._key(email), None)

    def _sweep(self, now: float) -> None:
        cutoff = now - self._window
        stale = [key for key, recent in self._log.items() if not recent or recent[-1] <= cutoff]
        for key in stale:
            del self._log[key]
        self._sweep_at = max(_SWEEP_FLOOR, 2 * len(self._log))
