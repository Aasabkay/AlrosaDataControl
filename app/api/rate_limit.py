import math
import time
from collections import deque

from app.config import LOGIN_MAX_ATTEMPTS, LOGIN_WINDOW_SECONDS

_attempts: dict[str, deque[float]] = {}
_SWEEP_EVERY = 256
_calls_since_sweep = 0


def _now() -> float:
    return time.monotonic()


def _sweep(cutoff: float) -> None:
    stale = [key for key, window in _attempts.items() if not window or window[-1] < cutoff]
    for key in stale:
        _attempts.pop(key, None)


def is_blocked(key: str) -> bool:
    window = _attempts.get(key)
    if not window:
        return False
    cutoff = _now() - LOGIN_WINDOW_SECONDS
    while window and window[0] < cutoff:
        window.popleft()
    if not window:
        _attempts.pop(key, None)
        return False
    return len(window) >= LOGIN_MAX_ATTEMPTS


def retry_after(key: str) -> int:
    window = _attempts.get(key)
    if not window:
        return LOGIN_WINDOW_SECONDS
    return max(1, math.ceil(window[0] + LOGIN_WINDOW_SECONDS - _now()))


def register_failure(key: str) -> None:
    global _calls_since_sweep
    now = _now()
    _attempts.setdefault(key, deque()).append(now)
    _calls_since_sweep += 1
    if _calls_since_sweep >= _SWEEP_EVERY:
        _calls_since_sweep = 0
        _sweep(now - LOGIN_WINDOW_SECONDS)


def reset(key: str) -> None:
    _attempts.pop(key, None)
