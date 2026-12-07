"""Throttling for the routes someone can hammer: sign-in, signup, reset mail, refresh and the waitlist.

Counts are kept in this process's memory. That is enough for the single web service in render.yaml; a restart clears
them, and with more than one instance each would count on its own, so move the counts to a shared store (Redis or
Mongo) before scaling out.
"""
import os
import time
from collections import defaultdict, deque
from typing import Optional

import logging
from fastapi import HTTPException, Request

# (tries, seconds). Sign-in is also counted per email, so one account can't be guessed at from many addresses.
LOGIN_IP = (20, 600)
LOGIN_EMAIL = (8, 600)
REGISTER_IP = (10, 3600)
FORGOT_IP = (5, 3600)
RESET_IP = (10, 3600)
REFRESH_IP = (60, 60)
WAITLIST_IP = (10, 3600)
UPLOAD_USER = (60, 600)  # photo uploads per signed-in account: a real person adds a few at a time, a script adds hundreds
REPORT_USER = (10, 3600)  # reports per signed-in account: enough for a bad day, too few to flood the queue
EXPORT_USER = (3, 3600)  # plant-notes exports per signed-in account: it reads everything they own
DELETE_USER = (5, 600)  # wrong passwords typed into the delete-account form, per signed-in account
EMAIL_CHANGE_USER = (5, 600)  # password guesses made through the change-email form, per signed-in account

_MAX_KEYS = 20000


class Limiter:
    def __init__(self):
        self._hits = defaultdict(deque)
        self._windows = {}  # each key's own window, so tidying up never judges a key by another call's window

    def _live(self, key: str, window: int, now: float):
        hits = self._hits.get(key)
        if hits is None:
            return None
        while hits and hits[0] <= now - window:
            hits.popleft()
        return hits

    def retry_after(self, key: str, limit: int, window: int, now: Optional[float] = None) -> Optional[int]:
        """Seconds to wait if this key is at its limit, else None. Counts nothing."""
        now = time.monotonic() if now is None else now
        hits = self._live(key, window, now)
        if hits and len(hits) >= limit:
            return max(1, int(hits[0] + window - now))
        return None

    def record(self, key: str, window: int, now: Optional[float] = None):
        now = time.monotonic() if now is None else now
        self._hits[key].append(now)
        self._windows[key] = window
        if len(self._hits) > _MAX_KEYS:
            self._drop_idle(now)

    def hit(self, key: str, limit: int, window: int, now: Optional[float] = None) -> Optional[int]:
        """Count one try. Returns None if it is allowed, or the seconds to wait if the limit is reached.
        A refused try is not counted, so hammering does not lengthen the wait."""
        now = time.monotonic() if now is None else now
        wait = self.retry_after(key, limit, window, now)
        if wait is None:
            self.record(key, window, now)
        return wait

    def _drop_idle(self, now: float):
        for key in [k for k, v in self._hits.items() if not v or v[-1] <= now - self._windows.get(k, 0)]:
            del self._hits[key]
            self._windows.pop(key, None)

    def reset(self):
        self._hits.clear()
        self._windows.clear()


limiter = Limiter()


def reset():
    limiter.reset()


def _trusted_hops() -> int:
    try:
        return max(1, int(os.environ.get("TRUSTED_PROXY_HOPS", "1")))
    except ValueError:
        return 1


def client_ip(request: Request) -> str:
    """The caller's address, counted from the right of X-Forwarded-For. Each proxy we run behind adds the address it
    saw to the end, so with TRUSTED_PROXY_HOPS proxies the caller is that many entries from the right. Entries
    further left come from the caller and can be made up, so they are ignored. The default is one proxy; confirm
    the real count on the deployed service (docs/deploy-backend.md) before relying on these limits."""
    entries = [e.strip() for e in request.headers.get("x-forwarded-for", "").split(",") if e.strip()]
    if entries:
        return entries[max(len(entries) - _trusted_hops(), 0)]
    return request.client.host if request.client else "unknown"


def refuse(wait: int, key: str = ""):
    # Log the kind of limit (the part of the key before the identifying value), never who it was about.
    import security_log
    security_log.event("auth.lockout", logging.WARNING, limit=":".join(key.split(":")[:2]), retry_after=wait)
    raise HTTPException(
        status_code=429,
        detail={"code": "rate_limited", "message": "Too many tries. Wait a few minutes and try again."},
        headers={"Retry-After": str(wait)},
    )


def check(key: str, rule: tuple):
    wait = limiter.hit(key, rule[0], rule[1])
    if wait is not None:
        refuse(wait, key)


def check_failures(key: str, rule: tuple):
    """Refuse if this key has already failed too often. Counts nothing: a try is only counted when it fails."""
    wait = limiter.retry_after(key, rule[0], rule[1])
    if wait is not None:
        refuse(wait, key)


def record_failure(key: str, rule: tuple):
    limiter.record(key, rule[1])


def by_ip(bucket: str, rule: tuple):
    """A route dependency that counts the call against the caller's address."""
    async def dependency(request: Request):
        check(f"{bucket}:ip:{client_ip(request)}", rule)
    return dependency
