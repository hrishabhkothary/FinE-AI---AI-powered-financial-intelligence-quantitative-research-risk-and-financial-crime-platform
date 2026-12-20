"""User administration, system information and audit-log access."""
from __future__ import annotations

import importlib.metadata as md
import platform
import re
import secrets
import string

from flask import current_app
from sqlalchemy import func, select

from ..engines.prediction.models import sklearn_status
from ..extensions import db
from ..models import AuditEvent, Role, User
from ..security.rbac import PERMISSIONS, ROLE_PERMISSIONS
from ..utilities.http import ApiError
from .common import audit, get_or_404

PASSWORD_RULE = "at least 12 characters including upper-case, lower-case, a digit and a symbol"


def validate_password(pw: str) -> None:
    if (len(pw or "") < 12 or not re.search(r"[A-Z]", pw) or not re.search(r"[a-z]", pw) or not re.search(r"\d", pw)
            or not re.search(r"[^A-Za-z0-9]", pw)):
        raise ApiError(f"Password must be {PASSWORD_RULE}.", 422, "weak_password")


def generate_password(n: int = 16) -> str:
    alphabet = string.ascii_letters + string.digits + "!@#$%^&*-_=+"
    while True:
        pw = "".join(secrets.choice(alphabet) for _ in range(n))
        try:
            validate_password(pw)
            return pw
        except ApiError:
            continue


def user_dict(u: User) -> dict:
    return {"id": u.id, "username": u.username, "full_name": u.full_name, "email": u.email, "role": u.role_name,
            "role_label": u.role.label if u.role else None, "active": u.active, "last_login_at": u.last_login_at,
            "created_at": u.created_at, "locked": bool(u.locked_until)}


def list_users() -> list[dict]:
    return [user_dict(u) for u in db.session.execute(select(User).order_by(User.id)).scalars()]


def create_user(actor, username: str, role: str, password: str | None = None, full_name: str = "", email: str | None = None) -> dict:
    if not re.fullmatch(r"[A-Za-z0-9_.-]{3,64}", username or ""):
        raise ApiError("Username must be 3-64 characters: letters, digits, '.', '_' or '-'.", 422, "validation_error")
    if db.session.execute(select(User).where(func.lower(User.username) == username.lower())).first():
        raise ApiError("Username already exists.", 409, "duplicate")
    r = db.session.execute(select(Role).where(Role.name == role)).scalar_one_or_none()
    if r is None:
        raise ApiError("Unknown role.", 422, "validation_error")
    generated = password is None
    password = password or generate_password()
    validate_password(password)
    u = User(username=username, full_name=full_name or username, email=email or None, role_id=r.id, active=True)
    u.set_password(password)
    db.session.add(u)
    db.session.flush()
    audit("admin.user_create", "user", u.id, {"username": username, "role": role}, user=actor)
    db.session.commit()
    out = user_dict(u)
    if generated:
        out["initial_password"] = password  # shown once to the administrator, never stored in plain text
    return out


def update_user(actor, uid: int, role: str | None = None, active: bool | None = None, reset_password: bool = False) -> dict:
    u = get_or_404(User, uid, "User")
    out = {}
    if role is not None:
        r = db.session.execute(select(Role).where(Role.name == role)).scalar_one_or_none()
        if r is None:
            raise ApiError("Unknown role.", 422, "validation_error")
        if u.id == actor.id and role != "admin":
            raise ApiError("You cannot remove your own administrator role.", 409, "self_lockout")
        u.role_id = r.id
    if active is not None:
        if u.id == actor.id and not active:
            raise ApiError("You cannot deactivate your own account.", 409, "self_lockout")
        u.active = bool(active)
    if reset_password:
        pw = generate_password()
        u.set_password(pw)
        u.failed_logins, u.locked_until = 0, None
        out["new_password"] = pw
    audit("admin.user_update", "user", uid, {"role": role, "active": active, "reset_password": reset_password}, user=actor)
    db.session.commit()
    return {**user_dict(u), **out}


def system_info() -> dict:
    cfg = current_app.config

    def ver(pkg):
        try:
            return md.version(pkg)
        except md.PackageNotFoundError:
            return None

    uri = cfg["SQLALCHEMY_DATABASE_URI"]
    return {
        "app": {"name": cfg["APP_NAME"], "version": cfg["APP_VERSION"], "environment": cfg["FINE_ENV"],
                "demo_mode": cfg["DEMO_MODE"]},
        "python": platform.python_version(), "platform": platform.platform(),
        "database": {"engine": uri.split(":", 1)[0], "location": "local SQLite file (instance/)" if uri.startswith("sqlite") else
                     "external server (credentials hidden)"},
        "packages": {p: ver(p) for p in ("Flask", "SQLAlchemy", "Flask-SQLAlchemy", "alembic", "anthropic", "reportlab",
                                         "requests", "waitress", "numpy", "scipy", "scikit-learn", "joblib")},
        "machine_learning": sklearn_status(),
        "integrations": {"ANTHROPIC_API_KEY": bool(cfg["ANTHROPIC_API_KEY"]), "ANTHROPIC_MODEL": cfg["ANTHROPIC_MODEL"],
                         "EODHD_API_KEY": bool(cfg["EODHD_API_KEY"]), "EODHD demo token": cfg["EODHD_USE_DEMO_TOKEN"],
                         "TIINGO_API_KEY": bool(cfg["TIINGO_API_KEY"]), "ALPHAVANTAGE_API_KEY": bool(cfg["ALPHAVANTAGE_API_KEY"]),
                         "FRED_API_KEY": bool(cfg["FRED_API_KEY"]), "SEC_USER_AGENT declares contact": "@" in cfg["SEC_USER_AGENT"]},
        "security": {"csrf": cfg["WTF_CSRF_ENABLED"], "rate_limiting": cfg["RATELIMIT_ENABLED"],
                     "secure_cookies": cfg["SESSION_COOKIE_SECURE"], "session_hours": cfg["PERMANENT_SESSION_LIFETIME"].total_seconds() / 3600,
                     "max_upload_mb": cfg["MAX_CONTENT_LENGTH"] // (1024 * 1024)},
        "roles": {r: sorted(p) for r, p in ROLE_PERMISSIONS.items()}, "permissions": PERMISSIONS,
    }


def audit_log(page: int, per_page: int, action: str | None = None, username: str | None = None, outcome: str | None = None):
    q = select(AuditEvent)
    if action:
        q = q.where(AuditEvent.action.like(f"{action[:60]}%"))
    if username:
        q = q.where(AuditEvent.username == username[:64])
    if outcome:
        q = q.where(AuditEvent.outcome == outcome)
    p = db.paginate(q.order_by(AuditEvent.id.desc()), page=page, per_page=per_page, error_out=False)
    return [{"id": e.id, "timestamp": e.timestamp, "username": e.username, "action": e.action, "object_type": e.object_type,
             "object_id": e.object_id, "outcome": e.outcome, "ip_address": e.ip_address, "details": e.details}
            for e in p.items], p
