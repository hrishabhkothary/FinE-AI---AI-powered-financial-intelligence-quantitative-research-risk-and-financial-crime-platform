"""REST API v1 (JSON). Every endpoint is permission-guarded; mutating calls require the CSRF header."""
from __future__ import annotations

import re

from flask import Blueprint, current_app, request
from flask_login import current_user

from ...security.guards import api_permission
from ...security.rbac import permissions_for
from ...services import tasks
from ...utilities.http import ok

api_bp = Blueprint("api", __name__)


def want_sync() -> bool:
    return request.args.get("sync") == "1" or current_app.config.get("TESTING", False)


@api_bp.get("/health")
def health():
    """Liveness probe (no authentication; reveals no configuration)."""
    from sqlalchemy import text

    from ...extensions import db

    try:
        db.session.execute(text("SELECT 1"))
        dbs = "ok"
    except Exception:
        dbs = "error"
    return ok({"status": "ok" if dbs == "ok" else "degraded", "database": dbs,
               "version": current_app.config["APP_VERSION"]})


@api_bp.get("/me")
@api_permission("market:read")
def me():
    """Current user, role and permissions."""
    return ok({"id": current_user.id, "username": current_user.username, "full_name": current_user.full_name,
               "role": current_user.role_name, "permissions": permissions_for(current_user.role_name)})


@api_bp.get("/tasks/<task_id>")
@api_permission("market:read")
def task_status(task_id):
    """Status/result of a background task (downloads, training, detection runs)."""
    return ok(tasks.get(task_id))


@api_bp.get("/openapi.json")
@api_permission("market:read")
def openapi():
    """OpenAPI 3.0 description generated from the live route table."""
    return ok(build_openapi(current_app))


def build_openapi(app) -> dict:
    paths: dict = {}
    for rule in app.url_map.iter_rules():
        if not rule.rule.startswith("/api/v1"):
            continue
        view = app.view_functions[rule.endpoint]
        doc = (view.__doc__ or "").strip()
        summary = doc.splitlines()[0] if doc else rule.endpoint
        path = re.sub(r"<(?:[a-z]+:)?([a-zA-Z_]+)>", r"{\1}", rule.rule)
        params = [{"name": p, "in": "path", "required": True, "schema": {"type": "integer" if "int:" in rule.rule else "string"}}
                  for p in rule.arguments]
        perm = getattr(view, "__fine_permission__", None)
        for method in sorted(rule.methods - {"HEAD", "OPTIONS"}):
            op = {"summary": summary, "operationId": f"{rule.endpoint}_{method.lower()}", "parameters": params,
                  "tags": [rule.rule.split("/")[3] if len(rule.rule.split("/")) > 3 else "system"],
                  "responses": {"200": {"description": "Success: {\"data\": ..., \"meta\": ...}"},
                                "401": {"description": "Not authenticated"}, "403": {"description": "Missing permission"},
                                "422": {"description": "Validation error"}}}
            if perm:
                op["x-required-permission"] = perm
                op["security"] = [{"sessionCookie": []}]
            if method in ("POST", "PUT", "PATCH", "DELETE"):
                op["parameters"] = params + [{"name": "X-CSRFToken", "in": "header", "required": True,
                                              "schema": {"type": "string"}}]
                op["requestBody"] = {"content": {"application/json": {"schema": {"type": "object"}}}}
            if len(doc.splitlines()) > 1:
                op["description"] = "\n".join(doc.splitlines()[1:]).strip()
            paths.setdefault(path, {})[method.lower()] = op
    return {"openapi": "3.0.3",
            "info": {"title": "FinE AI API", "version": app.config["APP_VERSION"],
                     "description": "Internal REST API of the FinE AI platform. Responses use the envelope "
                                    "{\"data\": ..., \"meta\": ...}; errors use {\"error\": {\"code\", \"message\"}}."},
            "servers": [{"url": "/"}],
            "components": {"securitySchemes": {"sessionCookie": {"type": "apiKey", "in": "cookie", "name": "fine_session"}}},
            "paths": dict(sorted(paths.items()))}


from . import fincrime, intelligence, investment, markets, platform  # noqa: E402,F401
