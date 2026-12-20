"""Request guards: permission decorators, rate limiting, security headers, log redaction."""
from __future__ import annotations

import logging
import re
import threading
import time
from collections import deque
from functools import wraps

from flask import abort, current_app, g, jsonify, request
from flask_login import current_user

# ------------------------------------------------------------------ redaction
_PATTERNS = [
    (re.compile(r"sk-ant-[A-Za-z0-9_\-]{8,}"), "sk-ant-***REDACTED***"),
    (re.compile(r"(?i)(api[_-]?key|api_token|apikey|token|secret|password|authorization)(\"?\s*[:=]\s*\"?)([^\s\"&,;]+)"),
     r"\1\2***REDACTED***"),
    (re.compile(r"(?i)(x-api-key\s*:\s*)(\S+)"), r"\1***REDACTED***"),
]
SENSITIVE_KEYS = {"password", "new_password", "secret", "token", "api_key", "apikey", "authorization",
                  "anthropic_api_key", "secret_key", "csrf_token"}


def redact(text: str) -> str:
    if not isinstance(text, str):
        return text
    for pat, rep in _PATTERNS:
        text = pat.sub(rep, text)
    return text


def redact_obj(obj):
    if isinstance(obj, dict):
        return {k: ("***REDACTED***" if str(k).lower() in SENSITIVE_KEYS else redact_obj(v)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [redact_obj(v) for v in obj[:200]]
    if isinstance(obj, str):
        return redact(obj)[:2000]
    return obj


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            record.msg = redact(str(record.msg))
            if record.args:
                record.args = tuple(redact(str(a)) for a in record.args) if isinstance(record.args, tuple) else record.args
        except Exception:  # never break logging
            pass
        return True


# --------------------------------------------------------------- rate limiting
class RateLimiter:
    """Sliding-window limiter held in memory (per process).  Bounded number of keys."""

    def __init__(self, max_keys: int = 10_000):
        self.max_keys = max_keys
        self.hits: dict = {}
        self.lock = threading.Lock()

    def hit(self, key: str, limit: int, window: int) -> tuple[bool, int]:
        now = time.monotonic()
        with self.lock:
            q = self.hits.get(key)
            if q is None:
                if len(self.hits) >= self.max_keys:
                    self.hits.pop(next(iter(self.hits)))
                q = self.hits[key] = deque()
            while q and now - q[0] > window:
                q.popleft()
            if len(q) >= limit:
                return False, max(1, int(window - (now - q[0])) + 1)
            q.append(now)
            return True, 0

    def reset(self) -> None:
        with self.lock:
            self.hits.clear()


limiter = RateLimiter()


def client_key() -> str:
    if current_user and getattr(current_user, "is_authenticated", False):
        return f"u{current_user.id}"
    return f"ip{request.remote_addr or 'unknown'}"


def rate_limit(bucket: str, limit: int, window: int = 60):
    def deco(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if current_app.config.get("RATELIMIT_ENABLED", True):
                ok, retry = limiter.hit(f"{bucket}:{client_key()}", limit, window)
                if not ok:
                    resp = jsonify({"error": {"code": "rate_limited", "message":
                                              f"Too many requests for '{bucket}'. Retry in {retry} s."}})
                    resp.status_code = 429
                    resp.headers["Retry-After"] = str(retry)
                    return resp
            return fn(*args, **kwargs)
        return wrapper
    return deco


# ---------------------------------------------------------------- permissions
def api_permission(permission: str):
    """JSON API guard: 401 if not logged in, 403 (audited) if the role lacks ``permission``."""
    def deco(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if not current_user.is_authenticated:
                return jsonify({"error": {"code": "unauthenticated", "message": "Login required."}}), 401
            if not current_user.has_permission(permission):
                from ..services.common import audit

                audit("permission_denied", "endpoint", request.endpoint, {"permission": permission}, outcome="denied",
                      commit=True)
                return jsonify({"error": {"code": "forbidden",
                                          "message": f"Your role does not have the '{permission}' permission."}}), 403
            g.permission = permission
            return fn(*args, **kwargs)
        wrapper.__fine_permission__ = permission
        return wrapper
    return deco


def page_permission(permission: str):
    def deco(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if not current_user.is_authenticated:
                return current_app.login_manager.unauthorized()
            if not current_user.has_permission(permission):
                abort(403)
            return fn(*args, **kwargs)
        return wrapper
    return deco


# -------------------------------------------------------------- HTTP headers
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
       "font-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'; "
       "object-src 'none'")


def apply_security_headers(response):
    response.headers.setdefault("Content-Security-Policy", CSP)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=()")
    response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    if request.is_secure:
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    if request.path.startswith("/api/") or (current_user and getattr(current_user, "is_authenticated", False)):
        if not request.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-store"
    return response
