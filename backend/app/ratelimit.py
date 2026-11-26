"""Sliding-window rate limits, in memory (enough for a single-instance demo)."""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

from fastapi import Request

from app.config import get_settings
from app.errors import UserError

WINDOW_SECONDS = 60.0
MAX_TRACKED_CLIENTS = 10_000

_hits: dict[str, deque[float]] = defaultdict(deque)
_all_hits: deque[float] = deque()
_lock = threading.Lock()


def reset() -> None:
    with _lock:
        _hits.clear()
        _all_hits.clear()


def _check(window: deque[float], limit: int, now: float, message: str) -> None:
    while window and now - window[0] > WINDOW_SECONDS:
        window.popleft()
    if limit > 0 and len(window) >= limit:
        wait = int(WINDOW_SECONDS - (now - window[0])) + 1
        raise UserError(f"{message} Try again in {wait} seconds.", 429)


def limit_requests(request: Request) -> None:
    """FastAPI dependency for endpoints that cost LLM quota or CPU."""
    settings = get_settings()
    # uvicorn fills this from X-Forwarded-For only for proxies listed in FORWARDED_ALLOW_IPS.
    client = request.client.host if request.client else "unknown"
    now = time.monotonic()
    with _lock:
        if len(_hits) > MAX_TRACKED_CLIENTS:
            _hits.clear()
        window = _hits[client]
        _check(window, settings.rate_limit_per_minute, now, "Too many requests.")
        _check(_all_hits, settings.global_rate_limit_per_minute, now, "The server is busy.")
        window.append(now)
        _all_hits.append(now)
