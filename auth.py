from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import HTTPException, Request


SESSION_COOKIE = os.getenv("JARVIS_SESSION_COOKIE", "carla_session")
CSRF_HEADER = "x-carla-csrf"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def now_iso() -> str:
    return _utcnow().isoformat()


def hash_password(password: str, *, iterations: int = 200_000) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return "pbkdf2_sha256${}${}${}".format(
        iterations,
        base64.b64encode(salt).decode("ascii"),
        base64.b64encode(digest).decode("ascii"),
    )


def verify_password(password: str, encoded: str) -> bool:
    try:
        algo, iterations_s, salt_b64, digest_b64 = encoded.split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        iterations = int(iterations_s)
        salt = base64.b64decode(salt_b64.encode("ascii"))
        expected = base64.b64decode(digest_b64.encode("ascii"))
        got = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
        return hmac.compare_digest(got, expected)
    except Exception:
        return False


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


@dataclass
class AuthContext:
    user_id: int
    username: str
    role: str
    session_id: str
    device_id: str | None
    csrf_token: str


def request_is_remote(request: Request) -> bool:
    host = (request.client.host if request.client else "") or ""
    return host not in {"127.0.0.1", "::1", "localhost", "testclient"}


def auth_mode() -> str:
    # MVP default: auth disabled. Partial M2 auth is present but not enabled by default.
    return os.getenv("JARVIS_AUTH_MODE", "off").strip().lower()


def auth_required(request: Request) -> bool:
    mode = auth_mode()
    if mode in {"off", "false", "0", "disabled", "none"}:
        return False
    if mode in {"all", "always", "on", "true", "1", "required"}:
        return True
    # auto: require auth for remote clients; localhost allowed for legacy/local desktop
    return request_is_remote(request)


def get_request_token(request: Request) -> str | None:
    cookie = request.cookies.get(SESSION_COOKIE)
    if cookie and cookie.strip():
        return cookie.strip()
    authz = request.headers.get("authorization", "").strip()
    if authz.lower().startswith("bearer "):
        tok = authz[7:].strip()
        return tok or None
    x = request.headers.get("x-carla-session", "").strip()
    return x or None


def require_csrf(request: Request, ctx: AuthContext) -> None:
    if request.method in {"GET", "HEAD", "OPTIONS"}:
        return
    supplied = request.headers.get(CSRF_HEADER, "").strip()
    if not supplied or not hmac.compare_digest(supplied, ctx.csrf_token):
        raise HTTPException(status_code=403, detail="CSRF validation failed")


def sanitize_username(name: str) -> str:
    cleaned = "".join(ch for ch in (name or "").strip().lower() if ch.isalnum() or ch in {"-", "_", "."})
    return cleaned[:64]


def session_expiry(hours: int | None = None) -> str:
    ttl = int(os.getenv("JARVIS_SESSION_HOURS", str(hours or 24 * 14)))
    ttl = max(1, min(ttl, 24 * 90))
    return (_utcnow() + timedelta(hours=ttl)).isoformat()
