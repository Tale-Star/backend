"""In-process abuse limits for the single API process used by the demo."""

from collections import OrderedDict
from math import ceil
from threading import Lock
from time import monotonic

from fastapi import HTTPException, Request, status


class AuthThrottle:
    window_seconds = 300
    max_active_keys = 4096

    def __init__(self) -> None:
        self._limits = {"register": 5, "login": 10, "pin-set": 5, "pin-validate": 5}
        self._windows: dict[str, OrderedDict[str, tuple[float, int]]] = {
            scope: OrderedDict() for scope in self._limits
        }
        self._lock = Lock()

    def retry_after(self, scope: str, key: str) -> int | None:
        with self._lock:
            now = monotonic()
            windows = self._windows[scope]
            while windows and next(iter(windows.values()))[0] <= now:
                windows.popitem(last=False)

            deadline, count = windows.get(key, (now + self.window_seconds, 0))
            if count >= self._limits[scope]:
                return ceil(deadline - now)
            if count == 0 and len(windows) >= self.max_active_keys:
                return ceil(next(iter(windows.values()))[0] - now)
            windows[key] = (deadline, count + 1)
            return None


def enforce_auth_limit(request: Request, scope: str, key: str | None = None) -> None:
    if key is None:
        key = request.client.host if request.client else "unknown"
    throttle: AuthThrottle = request.app.state.auth_throttle
    retry_after = throttle.retry_after(scope, key)
    if retry_after is not None:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many attempts. Try again later.",
            headers={"Retry-After": str(retry_after)},
        )
