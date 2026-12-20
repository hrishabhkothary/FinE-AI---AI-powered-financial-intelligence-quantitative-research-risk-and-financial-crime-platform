"""Cross-cutting service helpers: audit logging, settings, HTTP client, lookups."""
from __future__ import annotations

import logging
from datetime import date, datetime

from flask import current_app, g, has_app_context, has_request_context, request
from flask_login import current_user
from sqlalchemy import select

from ..extensions import db
from ..integrations.base import HttpClient
from ..models import AppSetting, AuditEvent, DataSource, utcnow
from ..security.guards import redact_obj
from ..utilities.http import ApiError

log = logging.getLogger("fine")


def current_uid() -> int | None:
    try:
        return current_user.id if current_user and current_user.is_authenticated else None
    except Exception:
        return None


def audit(action: str, object_type: str | None = None, object_id=None, details: dict | None = None,
          outcome: str = "success", user=None, commit: bool = False) -> None:
    """Append an immutable audit event (details are redacted before storage)."""
    try:
        u = user
        if u is None:
            try:
                u = current_user if current_user and current_user.is_authenticated else None
            except Exception:
                u = None
        if u is None and has_app_context():
            u = g.get("task_user")  # actions executed by a background task on behalf of a user
        ev = AuditEvent(action=action, object_type=object_type, object_id=str(object_id) if object_id is not None else None,
                        outcome=outcome, user_id=getattr(u, "id", None), username=getattr(u, "username", None),
                        ip_address=(request.remote_addr if has_request_context() else "cli"),
                        details=redact_obj(details or {}))
        db.session.add(ev)
        if commit:
            db.session.commit()
    except Exception as exc:  # auditing must never break the business operation
        log.error("audit write failed: %s", exc)


def get_setting(key: str, default=None):
    row = db.session.get(AppSetting, key)
    return row.value if row and row.value is not None else default


def set_setting(key: str, value, user_id: int | None = None) -> None:
    row = db.session.get(AppSetting, key)
    if row is None:
        row = AppSetting(key=key)
        db.session.add(row)
    row.value = value
    row.updated_by = user_id
    row.updated_at = utcnow()


def http_client() -> HttpClient:
    app = current_app
    client = app.extensions.get("fine_http")
    if client is None:
        client = HttpClient(timeout=app.config["HTTP_TIMEOUT"], max_retries=app.config["HTTP_MAX_RETRIES"],
                            cache_dir=app.config["CACHE_DIR"], cache_max_files=app.config["HTTP_CACHE_MAX_FILES"])
        app.extensions["fine_http"] = client
    return client


def source(key: str) -> DataSource:
    src = db.session.execute(select(DataSource).where(DataSource.key == key)).scalar_one_or_none()
    if src is None:
        raise ApiError(f"Data source '{key}' is not registered. Run setup to seed reference data.", 500, "missing_source")
    return src


def get_or_404(model, obj_id, what: str = "Object"):
    obj = db.session.get(model, obj_id)
    if obj is None:
        raise ApiError(f"{what} {obj_id} not found.", 404, "not_found")
    return obj


def iso(v):
    if isinstance(v, datetime):
        return v.replace(microsecond=0).isoformat() + "Z"
    if isinstance(v, date):
        return v.isoformat()
    return v


def user_label(user_id: int | None) -> str | None:
    if not user_id:
        return None
    from ..models import User

    u = db.session.get(User, user_id)
    return u.username if u else None
