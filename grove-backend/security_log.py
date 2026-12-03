"""One place for security events (sign-ins, lockouts, session endings, admin changes).

Each event is one JSON line on the "security" logger: what happened, who (an account id, or a masked email when
there isn't one yet), and where from. Never a password, a token, or a full email address. Alerts and a log drain
are set up on the host (see docs/deploy-backend.md); this is what they read.
"""
import json
import logging
import re

logger = logging.getLogger("security")


def mask_email(email) -> str:
    """maya@example.com -> m***@example.com. Enough to recognize, not enough to contact."""
    email = (email or "").strip()
    if not email:
        return ""
    local, at, domain = email.partition("@")
    return f"{local[:1]}***@{domain}" if at and local else "***"


def event(name: str, level: int = logging.INFO, **fields):
    clean = {k: v for k, v in fields.items() if v is not None}
    logger.log(level, json.dumps({"event": name, **clean}, default=str, sort_keys=True))


class RedactFileToken(logging.Filter):
    """A photo link carries a short-lived ?ft= token. Blank it out of the web server's access log."""

    _pattern = re.compile(r"([?&]ft=)[^&\s\"]+")

    def filter(self, record: logging.LogRecord) -> bool:
        record.args = tuple(self._pattern.sub(r"\1[REDACTED]", a) if isinstance(a, str) else a for a in (record.args or ()))
        return True
