"""
Login tokens and the in-memory rate limiter.

- Set ADMIN_PASSWORD_HASH + JWT_SECRET to require a login.
- Without ADMIN_PASSWORD_HASH the API answers only requests made on this computer,
  so a server with a missing setting is closed, not open.
"""
import logging
import os
import secrets
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Optional
from urllib.parse import urlsplit

import bcrypt
import jwt
from dotenv import load_dotenv
from fastapi import Header, HTTPException, Request

# Load .env so tokens are always available regardless of import order
load_dotenv()
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Login tokens
# ---------------------------------------------------------------------------
_ADMIN_USERNAME: str = os.getenv("ADMIN_USERNAME", "admin").strip()
_ADMIN_PASSWORD_HASH: str = os.getenv("ADMIN_PASSWORD_HASH", "").strip()
_JWT_SECRET: str = os.getenv("JWT_SECRET", "").strip()
if len(_JWT_SECRET) < 32:
    if _JWT_SECRET:
        logger.warning("JWT_SECRET is shorter than 32 characters and is ignored")
    _JWT_SECRET = secrets.token_hex(32)      # new on every start: users must log in again after a restart
_JWT_ALGORITHM = "HS256"
TOKEN_HOURS = 24

LOCAL_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})
# Checked when the username is wrong, so both answers take equally long
_DUMMY_HASH = bcrypt.hashpw(secrets.token_bytes(16), bcrypt.gensalt(12)).decode()


def login_configured() -> bool:
    return bool(_ADMIN_PASSWORD_HASH)


def verify_login(username: str, password: str) -> bool:
    """Slow by design (bcrypt): call it in a thread."""
    known = secrets.compare_digest(username.encode(), _ADMIN_USERNAME.encode())
    try:
        matches = bcrypt.checkpw(password.encode(), (_ADMIN_PASSWORD_HASH if known else _DUMMY_HASH).encode())
    except ValueError:                       # over 72 bytes, or a malformed hash in .env
        return False
    return known and matches


def create_access_token() -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode({"sub": _ADMIN_USERNAME, "iat": now, "exp": now + timedelta(hours=TOKEN_HOURS)},
                      _JWT_SECRET, algorithm=_JWT_ALGORITHM)


def token_expiry(token: Optional[str]) -> Optional[float]:
    """Unix time at which a valid token expires, or None if the token is not valid."""
    try:
        claims = jwt.decode(token or "", _JWT_SECRET, algorithms=[_JWT_ALGORITHM],
                            options={"require": ["exp", "sub"]})
    except jwt.InvalidTokenError:
        return None
    return float(claims["exp"]) if claims["sub"] == _ADMIN_USERNAME else None


def is_local_request(connection: Request) -> bool:
    """True for requests from this computer that no other website triggered in the browser."""
    client = connection.client.host if connection.client else ""
    host = urlsplit(f"//{connection.headers.get('host', '')}").hostname
    origin = connection.headers.get("origin")
    return (client in LOCAL_HOSTS and host in LOCAL_HOSTS
            and (origin is None or urlsplit(origin).hostname in LOCAL_HOSTS))


def require_auth(request: Request, authorization: Optional[str] = Header(default=None)) -> None:
    """FastAPI dependency: a valid Bearer token, or a local request when no login is set up."""
    if not login_configured():
        if is_local_request(request):
            return
        raise HTTPException(status_code=503, detail="Login is not set up. Set ADMIN_PASSWORD_HASH in backend/.env")
    scheme, _, token = (authorization or "").partition(" ")
    if scheme != "Bearer" or token_expiry(token.strip()) is None:
        raise HTTPException(status_code=401, detail="Not logged in, or the session has expired",
                            headers={"WWW-Authenticate": "Bearer"})


# ---------------------------------------------------------------------------
# In-memory rate limiter
# ---------------------------------------------------------------------------
class _RateLimiter:
    """Counts calls per key in a sliding window."""

    def __init__(self):
        self._buckets: dict[str, list[float]] = defaultdict(list)

    def check(self, key: str, max_calls: int, window_secs: int) -> None:
        now = time.monotonic()
        bucket = self._buckets[key]
        # Evict timestamps outside the window
        self._buckets[key] = [t for t in bucket if now - t < window_secs]
        if len(self._buckets[key]) >= max_calls:
            raise HTTPException(
                status_code=429,
                detail=f"Rate limit exceeded: max {max_calls} requests per {window_secs}s. Slow down.",
            )
        self._buckets[key].append(now)

    def recent(self, key: str, window_secs: int) -> int:
        """Number of recorded events in the window."""
        now = time.monotonic()
        return sum(now - t < window_secs for t in self._buckets.get(key, ()))

    def record(self, key: str) -> None:
        self._buckets[key].append(time.monotonic())

    def evict_old(self, window_secs: int = 900) -> None:
        """Periodically purge expired buckets to prevent unbounded memory growth."""
        now = time.monotonic()
        stale = [k for k, v in self._buckets.items() if not any(now - t < window_secs for t in v)]
        for k in stale:
            del self._buckets[k]


limiter = _RateLimiter()
MAX_FAILED_LOGINS = 10
FAILED_LOGIN_WINDOW = 900


def check_login_allowed(ip: str) -> None:
    if limiter.recent(f"failed-login:{ip}", FAILED_LOGIN_WINDOW) >= MAX_FAILED_LOGINS:
        raise HTTPException(status_code=429, detail="Too many failed logins. Try again in 15 minutes.")


def record_failed_login(ip: str) -> None:
    limiter.record(f"failed-login:{ip}")
    logger.warning("Failed login from %s", ip)


def rate_limit(request: Request, max_calls: int, window_secs: int) -> None:
    """At most `max_calls` per address and route."""
    client_ip = request.client.host if request.client else "unknown"
    limiter.check(f"{client_ip}:{request.url.path}", max_calls, window_secs)
