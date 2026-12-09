"""Simple in-memory sliding-window rate limiter for FastAPI endpoints."""

from __future__ import annotations

from collections import defaultdict, deque
import threading
import time

from fastapi import Depends, HTTPException, Request, status

from backend.app.core.config import Settings, get_settings


class SlidingWindowRateLimiter:
    """Thread-safe per-client-IP sliding 60-second rate limiter."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, client_key: str, limit_per_minute: int) -> None:
        if limit_per_minute <= 0:
            return
        now = time.monotonic()
        cutoff = now - 60.0
        with self._lock:
            bucket = self._hits[client_key]
            while bucket and bucket[0] < cutoff:
                bucket.popleft()
            if len(bucket) >= limit_per_minute:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Rate limit exceeded; retry shortly.",
                )
            bucket.append(now)

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


rate_limiter = SlidingWindowRateLimiter()


def enforce_rate_limit(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> None:
    """FastAPI dependency enforcing per-IP sliding-window rate limits."""
    client_host = request.client.host if request.client else "unknown"
    rate_limiter.check(client_host, settings.rate_limit_per_minute)
