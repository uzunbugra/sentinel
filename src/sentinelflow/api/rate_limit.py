# =============================================================================
# SentinelFlow API - Rate Limits (SF-606)
# =============================================================================
"""
Per-minute limits for login, token refresh and scoring; past a limit the answer
is ``429`` with ``Retry-After``.

* login: *failed* attempts per client address. Successful logins are free, so a
  classroom behind one address can sign in at the same time.
* refresh: requests per client address.
* scoring (``risk/score`` and ``POST /transactions``): requests per user. The
  ``X-API-Key`` service path is not limited.

The counters live in the API process (one instance, see the Sprint 6 plan) and
start empty after a restart. The client address is ``request.client``: uvicorn
replaces it with ``X-Forwarded-For`` only for the proxies in
``FORWARDED_ALLOW_IPS``, so other clients cannot choose their own address.
"""

from __future__ import annotations

import ipaddress
import math
import threading
import time
from collections import deque
from collections.abc import Callable
from typing import Any

from fastapi import Depends, HTTPException, Request
from loguru import logger

from sentinelflow.auth.dependencies import require_analyst
from sentinelflow.config import get_settings
from sentinelflow.contracts import User

WINDOW_SECONDS = 60.0

RATE_LIMITED: dict[int | str, dict[str, Any]] = {
    429: {
        "description": "Too many requests; `Retry-After` has the seconds to wait",
        "headers": {"Retry-After": {"schema": {"type": "integer"}}},
    }
}


class RateLimit:
    """Sliding one-minute window per key. ``limit()`` of 0 turns it off."""

    def __init__(
        self, name: str, limit: Callable[[], int], clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._name = name
        self._limit = limit
        self._clock = clock
        self._events: dict[str, deque[float]] = {}
        self._next_sweep = 0.0
        self._lock = threading.RLock()  # routes run in threads

    def check(self, key: str) -> None:
        """Raise 429 when ``key`` has used up its window; counts nothing."""
        limit, now = self._limit(), self._clock()
        events = self._events.get(key)
        if not limit or events is None:
            return
        self._expire(events, now)
        if len(events) < limit:
            return
        # The slot that has to become free, also after the limit was lowered.
        wait = max(1, math.ceil(events[-limit] + WINDOW_SECONDS - now))
        logger.warning(f"Rate limit '{self._name}' reached for {key}")
        raise HTTPException(
            status_code=429,
            detail={
                "code": "rate_limited",
                "message": f"Too many requests. Try again in {wait} seconds",
                "retry_after": wait,
            },
            headers={"Retry-After": str(wait)},
        )

    def add(self, key: str) -> None:
        if not self._limit():
            return
        now = self._clock()
        if now >= self._next_sweep:
            self._sweep(now)
        self._events.setdefault(key, deque()).append(now)

    def take(self, key: str) -> None:
        """``check`` and ``add`` in one step, so parallel requests cannot pass together."""
        with self._lock:
            self.check(key)
            self.add(key)

    def give_back(self, key: str) -> None:
        """Undo the latest ``take`` of a request that turned out not to count."""
        with self._lock:
            if events := self._events.get(key):
                events.pop()

    def reset(self) -> None:
        self._events.clear()

    def _sweep(self, now: float) -> None:
        """Forget idle keys once per window, so changing addresses do not fill the memory."""
        self._next_sweep = now + WINDOW_SECONDS
        for key, events in list(self._events.items()):
            self._expire(events, now)
            if not events:
                del self._events[key]

    @staticmethod
    def _expire(events: deque[float], now: float) -> None:
        while events and events[0] <= now - WINDOW_SECONDS:
            events.popleft()


login_failures = RateLimit("login", lambda: get_settings().rate_limit.login_failures)
refreshes = RateLimit("refresh", lambda: get_settings().rate_limit.refresh)
scorings = RateLimit("scoring", lambda: get_settings().rate_limit.scoring)


def client_key(request: Request) -> str:
    """Address of the client; an IPv6 client owns its whole /64 network."""
    host = request.client.host if request.client else "unknown"
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return host
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped:
            return str(address.ipv4_mapped)
        return str(ipaddress.ip_network((address, 64), strict=False))
    return str(address)


def limit_refresh(request: Request) -> None:
    refreshes.take(client_key(request))


async def scoring_user(user: User = Depends(require_analyst)) -> User:
    """``require_analyst`` with the scoring limit of that user."""
    if user is not None:
        scorings.take(user.user_id)
    return user
