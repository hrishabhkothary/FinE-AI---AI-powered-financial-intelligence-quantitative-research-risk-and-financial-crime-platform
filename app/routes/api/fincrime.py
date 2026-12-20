"""Fraud, AML, sanctions-screening and case-management endpoints."""
from __future__ import annotations

from flask import request
from flask_login import current_user

from ...security.guards import api_permission, rate_limit
from ...services import aml_service as aml
from ...services import case_service as cases
from ...services import fraud_service as fraud
from ...services import screening_service as scr
from ...services import tasks
from ...utilities.http import ApiError, body_json, ok, page_meta, pagination_args, v_num, v_str
from . import api_bp, want_sync


# ------------------------------------------------------------------ fraud
@api_bp.get("/fraud/config")
@api_permission("fraud:read")
def fraud_config():
    """Fraud rule thresholds, weights and alert threshold."""
    return ok(fraud.get_config())


@api_bp.put("/fraud/config")
@api_permission("fraud:write")
def fraud_config_set():
    """Update fraud settings (partial object)."""
    return ok(fraud.set_config(body_json(), current_user))


@api_bp.post("/fraud/run")
@api_permission("fraud:write")
@rate_limit("fraud_run", 10)
def fraud_run():
    """Run fraud detection: {dataset, use_model, days}. Background task."""
    b = body_json()
    ds = v_str(b, "dataset", True, max_len=40)
    days = b.get("days")
    days = int(v_num(b, "days", lo=1, hi=3650, integer=True)) if days not in (None, "") else None
    return ok(tasks.submit("fraud_run", fraud.run_detection, current_user, ds, bool(b.get("use_model", True)), days,
                           user=current_user, sync=want_sync()), 202)


@api_bp.get("/fraud/alerts")
@api_permission("fraud:read")
def fraud_alerts():
    """Fraud alerts (?status=&priority=&dataset=&min_score=)."""
    a = request.args
    items, p = fraud.list_alerts(*pagination_args(), a.get("status"), a.get("priority"), a.get("dataset"),
                                 a.get("min_score", type=float))
    return ok(items, **page_meta(p))


@api_bp.get("/fraud/alerts/<int:aid>")
@api_permission("fraud:read")
def fraud_alert(aid):
    """Alert detail with explanation and account history."""
    return ok(fraud.get_alert(aid))


@api_bp.patch("/fraud/alerts/<int:aid>")
@api_permission("fraud:write")
def fraud_alert_update(aid):
    """Update alert: {status, note, assigned_to}."""
    b = body_json()
    return ok(fraud.update_alert(aid, current_user, b.get("status"), b.get("note"), b.get("assigned_to")))


@api_bp.get("/fraud/stats")
@api_permission("fraud:read")
def fraud_stats():
    """Alert counts, last run statistics and available datasets."""
    return ok(fraud.stats())


# ------------------------------------------------------------------ AML
@api_bp.get("/aml/config")
@api_permission("aml:read")
def aml_config():
    """AML rule configuration (thresholds, windows, high-risk jurisdictions)."""
    return ok(aml.get_config())


@api_bp.put("/aml/config")
@api_permission("aml:write")
def aml_config_set():
    """Update AML rule parameters: {rule_key: {param: value}}."""
    return ok(aml.set_config(body_json(), current_user))


@api_bp.post("/aml/run")
@api_permission("aml:write")
@rate_limit("aml_run", 10)
def aml_run():
    """Run AML transaction monitoring on a dataset: {dataset}. Background task."""
    ds = v_str(body_json(), "dataset", default="synthetic_aml", max_len=40)
    return ok(tasks.submit("aml_run", aml.run_monitoring, current_user, ds, user=current_user, sync=want_sync()), 202)


@api_bp.get("/aml/alerts")
@api_permission("aml:read")
def aml_alerts():
    """AML alerts (?status=&priority=&rule=&customer_id=)."""
    a = request.args
    items, p = aml.list_alerts(*pagination_args(), a.get("status"), a.get("priority"), a.get("rule"),
                               a.get("customer_id", type=int))
    return ok(items, **page_meta(p))


@api_bp.get("/aml/alerts/<int:aid>")
@api_permission("aml:read")
def aml_alert(aid):
    """AML alert with evidence and transactions."""
    return ok(aml.get_alert(aid))


@api_bp.patch("/aml/alerts/<int:aid>")
@api_permission("aml:write")
def aml_alert_update(aid):
    """Update AML alert: {status, note, assigned_to}."""
    b = body_json()
    return ok(aml.update_alert(aid, current_user, b.get("status"), b.get("note"), b.get("assigned_to")))


@api_bp.get("/aml/stats")
@api_permission("aml:read")
def aml_stats():
    """AML statistics by status, rule, priority and customer risk."""
    return ok(aml.stats())


@api_bp.get("/aml/customers")
@api_permission("aml:read")
def aml_customers():
    """Customer / entity risk list (?category=&q=)."""
    items, p = aml.list_customers(*pagination_args(), request.args.get("category"), request.args.get("q"))
    return ok(items, **page_meta(p))


@api_bp.get("/aml/customers/<int:cid>")
@api_permission("aml:read")
def aml_customer(cid):
    """Customer risk profile: components, accounts, activity, counterparties, alerts, cases, screening."""
    return ok(aml.customer_profile(cid))


@api_bp.post("/aml/rescore")
@api_permission("aml:write")
def aml_rescore():
    """Recompute every customer's risk score."""
    return ok({"rescored": aml.rescore_customers()})


# ------------------------------------------------------------------ screening
@api_bp.get("/screening/status")
@api_permission("aml:read")
def screening_status():
    """Loaded watchlists, version, age and coverage gaps."""
    return ok(scr.status())


@api_bp.post("/screening/screen")
@api_permission("aml:write")
@rate_limit("screen", 60)
def screening_screen():
    """Screen a name: {name, entity_type, customer_id, threshold}."""
    b = body_json()
    return ok(scr.screen(current_user, v_str(b, "name", True, max_len=300), b.get("entity_type"), b.get("customer_id"),
                         v_num(b, "threshold", lo=0.7, hi=1.0)))


@api_bp.post("/screening/batch")
@api_permission("aml:write")
def screening_batch():
    """Screen all customers against the loaded list. Background task."""
    return ok(tasks.submit("screen_batch", scr.batch_screen_customers, current_user, user=current_user, sync=want_sync()), 202)


@api_bp.get("/screening/results")
@api_permission("aml:read")
def screening_results():
    """Screening results (?status=&disposition=)."""
    items, p = scr.results(*pagination_args(), request.args.get("status"), request.args.get("disposition"))
    return ok(items, **page_meta(p))


@api_bp.patch("/screening/results/<int:rid>")
@api_permission("aml:write")
def screening_disposition(rid):
    """Disposition a potential match: {disposition, note}."""
    b = body_json()
    return ok(scr.set_disposition(rid, current_user, v_str(b, "disposition", True), b.get("note") or ""))


@api_bp.get("/screening/watchlist")
@api_permission("aml:read")
def screening_watchlist():
    """Search the loaded OFAC SDN list (?q=)."""
    items, p = scr.search_watchlist(request.args.get("q", ""), *pagination_args())
    return ok(items, **page_meta(p))


# ------------------------------------------------------------------ cases
@api_bp.get("/cases")
@api_permission("cases:read")
def list_cases():
    """Investigation cases (?status=&priority=&case_type=&assigned_to=)."""
    a = request.args
    items, p = cases.list_cases(*pagination_args(), a.get("status"), a.get("priority"), a.get("case_type"), a.get("assigned_to"))
    return ok(items, **page_meta(p))


@api_bp.post("/cases")
@api_permission("cases:write")
def create_case():
    """Create a case: {title, case_type, priority, customer_id, summary, assigned_to, due_date, links}."""
    return ok(cases.create_case(current_user, body_json()), 201)


@api_bp.post("/cases/from-alert")
@api_permission("cases:write")
def case_from_alert():
    """Open a case from an alert: {alert_type: aml_alert|fraud_alert|screening_result, alert_id}."""
    b = body_json()
    try:
        aid = int(b.get("alert_id"))
    except (TypeError, ValueError):
        raise ApiError("alert_id must be an integer.", 422, "validation_error")
    return ok(cases.create_from_alert(current_user, v_str(b, "alert_type", True), aid), 201)


@api_bp.get("/cases/stats")
@api_permission("cases:read")
def case_stats():
    """Case statistics and allowed statuses/decisions."""
    return ok(cases.stats())


@api_bp.get("/cases/<int:cid>")
@api_permission("cases:read")
def get_case(cid):
    """Case with notes, linked records and full event history."""
    return ok(cases.get_case(cid))


@api_bp.patch("/cases/<int:cid>")
@api_permission("cases:write")
def update_case(cid):
    """Update status, priority, assignee, due date or summary."""
    return ok(cases.update_case(cid, current_user, body_json()))


@api_bp.post("/cases/<int:cid>/notes")
@api_permission("cases:write")
def case_note(cid):
    """Add an investigation note: {body}."""
    return ok(cases.add_note(cid, current_user, body_json().get("body", "")), 201)


@api_bp.post("/cases/<int:cid>/links")
@api_permission("cases:write")
def case_link(cid):
    """Attach a supporting record: {object_type, object_id, note}."""
    b = body_json()
    try:
        oid = int(b.get("object_id"))
    except (TypeError, ValueError):
        raise ApiError("object_id must be an integer.", 422, "validation_error")
    return ok(cases.add_link(cid, current_user, v_str(b, "object_type", True), oid, b.get("note")), 201)


@api_bp.post("/cases/<int:cid>/decision")
@api_permission("cases:write")
def case_decision(cid):
    """Record the decision and close: {decision, rationale}."""
    b = body_json()
    return ok(cases.decide(cid, current_user, v_str(b, "decision", True), b.get("rationale", "")))
