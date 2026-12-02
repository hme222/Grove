"""Throttling for the routes someone can hammer: sign-in, signup, reset mail, refresh and the waitlist.

Counts are kept in this process's memory. That is enough for the single web service in render.yaml; a restart clears
them, and with more than one instance each would count on its own, so move the counts to a shared store (Redis or
Mongo) before scaling out.
"""
import time
from collections import defaultdict, deque
from typing import Optional

from fastapi import HTTPException, Request

# (tries, seconds). Sign-in is also counted per email, so one account can't be guessed at from many addresses.
LOGIN_IP = (20, 600)
LOGIN_EMAIL = (8, 600)
REGISTER_IP = (10, 3600)
FORGOT_IP = (5, 3600)
RESET_IP = (10, 3600)
REFRESH_IP = (60, 60)
WAITLIST_IP = (10, 3600)

_MAX_KEYS = 20000


class Limiter:
    def __init__(self):
        self._hits = defaultdict(deque)

    def hit(self, key: str, limit: int, window: int, now: Optional[float] = None) -> Optional[int]:
        """Count one try. Returns None if it is allowed, or the seconds to wait if the limit is reached.
        A refused try is not counted, so hammering does not lengthen the wait."""
        now = time.monotonic() if now is None else now
        hits = self._hits[key]
        while hits and hits[0] <= now - window:
            hits.popleft()
        if len(hits) >= limit:
            return max(1, int(hits[0] + window - now))
        hits.append(now)
        if len(self._hits) > _MAX_KEYS:
            self._drop_idle(now, window)
        return None

    def _drop_idle(self, now: float, window: int):
        for key in [k for k, v in self._hits.items() if not v or v[-1] <= now - window]:
            del self._hits[key]

    def reset(self):
        self._hits.clear()


limiter = Limiter()


def reset():
    limiter.reset()


def client_ip(request: Request) -> str:
    """The caller's address. Behind Render's proxy the last X-Forwarded-For entry is the one the proxy added; the
    earlier ones come from the caller and can be made up, so they are ignored."""
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[-1].strip() or "unknown"
    return request.client.host if request.client else "unknown"


def refuse(wait: int):
    raise HTTPException(
        status_code=429,
        detail={"code": "rate_limited", "message": "Too many tries. Wait a few minutes and try again."},
        headers={"Retry-After": str(wait)},
    )


def check(key: str, rule: tuple):
    wait = limiter.hit(key, rule[0], rule[1])
    if wait is not None:
        refuse(wait)


def by_ip(bucket: str, rule: tuple):
    """A route dependency that counts the call against the caller's address."""
    async def dependency(request: Request):
        check(f"{bucket}:ip:{client_ip(request)}", rule)
    return dependency
