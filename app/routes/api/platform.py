"""Data-source, report and administration endpoints."""
from __future__ import annotations

from flask import request, send_file
from flask_login import current_user

from ...security.guards import api_permission, rate_limit
from ...services import admin_service as adm
from ...services import data_service as ds
from ...services import report_service as rep
from ...services import tasks
from ...utilities.http import ApiError, body_json, ok, page_meta, pagination_args, v_str, v_symbol
from . import api_bp, want_sync

REFRESH = {
    "market": lambda u, b: ds.refresh_market(b.get("symbols"), u.id if u else None),
    "macro": lambda u, b: ds.refresh_macro(u.id if u else None),
    "fundamentals": lambda u, b: ds.refresh_fundamentals(b.get("tickers"), u.id if u else None),
    "sanctions": lambda u, b: ds.refresh_sanctions(u.id if u else None),
    "german_credit": lambda u, b: ds.load_german_credit(u.id if u else None),
    "creditcard": lambda u, b: ds.load_creditcard(int(b["limit"]) if b.get("limit") else None, u.id if u else None),
    "synthetic_transactions": lambda u, b: ds.generate_synthetic_transactions(int(b.get("customers", 220)),
                                                                              int(b.get("days", 150)), int(b.get("seed", 42)),
                                                                              u.id if u else None),
}


@api_bp.get("/data/sources")
@api_permission("data:read")
def data_sources():
    """Data-source registry: provider, licence, nature, coverage, limitations, freshness, health."""
    return ok(ds.registry())


@api_bp.post("/data/sources/<key>/health")
@api_permission("data:read")
@rate_limit("health", 20)
def data_health(key):
    """Run a live health check against one provider."""
    return ok(ds.health_check(key[:60]))


@api_bp.post("/data/refresh/<kind>")
@api_permission("data:ingest")
@rate_limit("refresh", 10)
def data_refresh(kind):
    """Refresh / load data: market | macro | fundamentals | sanctions | german_credit | creditcard | synthetic_transactions."""
    fn = REFRESH.get(kind)
    if fn is None:
        raise ApiError(f"Unknown refresh kind '{kind}'.", 404, "not_found")
    b = body_json()
    return ok(tasks.submit(f"refresh_{kind}", fn, current_user, b, user=current_user, sync=want_sync()), 202)


@api_bp.get("/data/jobs")
@api_permission("data:read")
def data_jobs():
    """Ingestion job history (?source=)."""
    items, p = ds.list_jobs(*pagination_args(), request.args.get("source"))
    return ok(items, **page_meta(p))


@api_bp.post("/data/upload/transactions")
@api_permission("data:ingest")
@rate_limit("upload", 10)
def upload_transactions():
    """Upload a transactions CSV (multipart field 'file'; optional 'format': fine_standard|ibm_amlworld|paysim)."""
    f = request.files.get("file")
    if f is None:
        raise ApiError("Attach a CSV file in the 'file' field.", 422, "validation_error")
    fmt = request.form.get("format") or None
    if fmt and fmt not in ("fine_standard", "ibm_amlworld", "paysim"):
        raise ApiError("Unknown format.", 422, "validation_error")
    return ok(ds.import_transactions(f, fmt, current_user.id), 201)


@api_bp.post("/data/upload/prices")
@api_permission("data:ingest")
@rate_limit("upload", 10)
def upload_prices():
    """Upload an OHLCV CSV for a new user symbol (fields: file, symbol, name, asset_class)."""
    f = request.files.get("file")
    if f is None:
        raise ApiError("Attach a CSV file in the 'file' field.", 422, "validation_error")
    sym = v_symbol(request.form.get("symbol"))
    ac = request.form.get("asset_class", "equity")
    if ac not in ("equity", "etf", "crypto", "fx", "commodity"):
        raise ApiError("Invalid asset_class.", 422, "validation_error")
    return ok(ds.import_prices(f, sym, (request.form.get("name") or "")[:160], ac, current_user.id), 201)


# ------------------------------------------------------------------ reports
@api_bp.get("/reports/types")
@api_permission("market:read")
def report_types():
    """Report types, required permission and formats."""
    return ok([{"type": k, "title": v[0], "permission": v[1], "allowed": current_user.has_permission(v[1]),
                "formats": list(rep.FORMATS)} for k, v in rep.REPORT_TYPES.items()])


@api_bp.post("/reports")
@api_permission("reports:generate")
@rate_limit("reports", 20)
def create_report():
    """Generate a report: {type, format, params}."""
    b = body_json()
    params = b.get("params") or {}
    if not isinstance(params, dict):
        raise ApiError("params must be an object.", 422, "validation_error")
    return ok(rep.generate(v_str(b, "type", True), v_str(b, "format", default="pdf"), params, current_user), 201)


@api_bp.get("/reports")
@api_permission("market:read")
def list_reports():
    """Generated report artifacts."""
    items, p = rep.list_artifacts(*pagination_args())
    return ok(items, **page_meta(p))


@api_bp.get("/reports/<int:aid>/download")
@api_permission("market:read")
def download_report(aid):
    """Download a generated report file."""
    path, a = rep.artifact_path(aid, current_user)
    mime = {"pdf": "application/pdf", "csv": "text/csv", "json": "application/json"}[a.file_format]
    return send_file(path, mimetype=mime, as_attachment=True, download_name=a.file_name)


# ------------------------------------------------------------------ administration
@api_bp.get("/admin/system")
@api_permission("market:read")
def system_info():
    """Versions, configuration flags (no secrets), ML availability and the role matrix."""
    return ok(adm.system_info())


@api_bp.get("/admin/users")
@api_permission("admin:manage")
def users():
    """All users."""
    return ok(adm.list_users())


@api_bp.post("/admin/users")
@api_permission("admin:manage")
def create_user():
    """Create a user: {username, role, full_name, email, password?} (password generated if omitted)."""
    b = body_json()
    return ok(adm.create_user(current_user, v_str(b, "username", True, max_len=64), v_str(b, "role", True, max_len=40),
                              b.get("password") or None, v_str(b, "full_name", default="", max_len=120),
                              v_str(b, "email", default=None, max_len=255)), 201)


@api_bp.patch("/admin/users/<int:uid>")
@api_permission("admin:manage")
def update_user(uid):
    """Change role, activate/deactivate or reset password: {role, active, reset_password}."""
    b = body_json()
    return ok(adm.update_user(current_user, uid, b.get("role"), b.get("active"), bool(b.get("reset_password"))))


@api_bp.get("/admin/audit")
@api_permission("admin:manage")
def audit_log():
    """Audit trail (?action=&username=&outcome=)."""
    a = request.args
    items, p = adm.audit_log(*pagination_args(50), a.get("action"), a.get("username"), a.get("outcome"))
    return ok(items, **page_meta(p))
