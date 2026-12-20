"""Investigation case management with a complete, append-only event trail."""
from __future__ import annotations

from datetime import date

from sqlalchemy import func, select

from ..extensions import db
from ..models import (AMLAlert, CaseEvent, CaseLink, CaseNote, Customer, FraudAlert, InvestigationCase,
                      ScreeningResult, Transaction, User, utcnow)
from ..utilities.http import ApiError
from .common import audit, get_or_404, user_label

STATUSES = ["open", "in_progress", "pending_information", "escalated", "closed"]
PRIORITIES = ["low", "medium", "high", "critical"]
TYPES = ["fraud", "aml", "sanctions", "other"]
DECISIONS = {
    "no_further_action": "No further action - activity explained",
    "false_positive": "False positive - alert logic triggered on legitimate activity",
    "escalate_for_regulatory_reporting_review": "Escalate to the MLRO / compliance for regulatory-reporting review",
    "account_restricted": "Account restriction recommended",
    "customer_exit_recommended": "Customer exit recommended",
}
LINK_TYPES = {"fraud_alert": FraudAlert, "aml_alert": AMLAlert, "transaction": Transaction,
              "screening_result": ScreeningResult, "customer": Customer}


def _event(case: InvestigationCase, user, event_type: str, frm=None, to=None, details=None) -> None:
    db.session.add(CaseEvent(case_id=case.id, actor_id=getattr(user, "id", None), event_type=event_type,
                             from_value=None if frm is None else str(frm)[:120], to_value=None if to is None else str(to)[:120],
                             details=details))


def _next_ref() -> str:
    year = date.today().year
    n = db.session.scalar(select(func.count(InvestigationCase.id)).where(InvestigationCase.case_ref.like(f"CASE-{year}-%"))) or 0
    return f"CASE-{year}-{n + 1:04d}"


def _check_user(uid):
    if uid in (None, "", 0):
        return None
    u = db.session.get(User, int(uid))
    if u is None or not u.active:
        raise ApiError("Assignee not found or inactive.", 422, "validation_error")
    return u.id


def create_case(user, payload: dict) -> dict:
    title = (payload.get("title") or "").strip()
    if not 3 <= len(title) <= 200:
        raise ApiError("title must be 3-200 characters.", 422, "validation_error")
    ctype = payload.get("case_type", "aml")
    prio = payload.get("priority", "medium")
    if ctype not in TYPES or prio not in PRIORITIES:
        raise ApiError("Invalid case_type or priority.", 422, "validation_error")
    cust = payload.get("customer_id")
    if cust:
        get_or_404(Customer, int(cust), "Customer")
    case = InvestigationCase(case_ref=_next_ref(), title=title, case_type=ctype, priority=prio,
                             customer_id=int(cust) if cust else None, assigned_to=_check_user(payload.get("assigned_to")),
                             created_by=user.id, summary=(payload.get("summary") or "")[:5000], status="open")
    due = payload.get("due_date")
    if due:
        try:
            case.due_date = date.fromisoformat(str(due)[:10])
        except ValueError:
            raise ApiError("due_date must be YYYY-MM-DD.", 422, "validation_error")
    db.session.add(case)
    db.session.flush()
    _event(case, user, "created", None, "open", {"title": title})
    for link in payload.get("links") or []:
        _add_link(case, user, link.get("object_type"), link.get("object_id"), link.get("note"))
    audit("case.create", "case", case.id, {"ref": case.case_ref})
    db.session.commit()
    return get_case(case.id)


def create_from_alert(user, alert_type: str, alert_id: int) -> dict:
    if alert_type == "aml_alert":
        a = get_or_404(AMLAlert, alert_id, "AML alert")
        payload = {"title": f"{a.rule_code}: {a.rule_name}", "case_type": "aml", "priority": a.priority,
                   "customer_id": a.customer_id, "summary": a.explanation,
                   "links": [{"object_type": "aml_alert", "object_id": a.id}]}
        a.status = "escalated" if a.status == "new" else a.status
    elif alert_type == "fraud_alert":
        a = get_or_404(FraudAlert, alert_id, "Fraud alert")
        cust = a.transaction.from_account.customer_id if a.transaction and a.transaction.from_account else None
        payload = {"title": f"Fraud alert {a.id}: score {a.score:.0f}", "case_type": "fraud", "priority": a.priority,
                   "customer_id": cust, "summary": a.explanation,
                   "links": [{"object_type": "fraud_alert", "object_id": a.id},
                             {"object_type": "transaction", "object_id": a.transaction_id}]}
        a.status = "escalated" if a.status == "new" else a.status
    elif alert_type == "screening_result":
        s = get_or_404(ScreeningResult, alert_id, "Screening result")
        payload = {"title": f"Sanctions potential match: {s.query_name}", "case_type": "sanctions", "priority": "high",
                   "customer_id": s.customer_id, "summary": f"Top score {s.top_score} against {s.list_version}",
                   "links": [{"object_type": "screening_result", "object_id": s.id}]}
    else:
        raise ApiError("alert_type must be aml_alert, fraud_alert or screening_result.", 422, "validation_error")
    return create_case(user, payload)


def _add_link(case, user, object_type, object_id, note=None):
    model = LINK_TYPES.get(object_type)
    if model is None:
        raise ApiError(f"object_type must be one of {', '.join(LINK_TYPES)}.", 422, "validation_error")
    get_or_404(model, int(object_id), object_type)
    if db.session.execute(select(CaseLink).where(CaseLink.case_id == case.id, CaseLink.object_type == object_type,
                                                 CaseLink.object_id == int(object_id))).first():
        return
    db.session.add(CaseLink(case_id=case.id, object_type=object_type, object_id=int(object_id), note=(note or "")[:300],
                            added_by=user.id))
    _event(case, user, "record_linked", None, f"{object_type}:{object_id}")


def add_link(cid: int, user, object_type: str, object_id: int, note: str | None = None) -> dict:
    case = _open_case(cid)
    _add_link(case, user, object_type, object_id, note)
    db.session.commit()
    return get_case(cid)


def _open_case(cid: int) -> InvestigationCase:
    case = get_or_404(InvestigationCase, cid, "Case")
    if case.status == "closed":
        raise ApiError("Case is closed. Reopen it (status update) before changing it.", 409, "case_closed")
    return case


def add_note(cid: int, user, body: str) -> dict:
    case = get_or_404(InvestigationCase, cid, "Case")
    body = (body or "").strip()
    if not 2 <= len(body) <= 10_000:
        raise ApiError("Note must be 2-10,000 characters.", 422, "validation_error")
    db.session.add(CaseNote(case_id=cid, author_id=user.id, body=body))
    _event(case, user, "note_added", None, None, {"chars": len(body)})
    db.session.commit()
    return get_case(cid)


def update_case(cid: int, user, payload: dict) -> dict:
    case = get_or_404(InvestigationCase, cid, "Case")
    if "status" in payload:
        s = payload["status"]
        if s not in STATUSES:
            raise ApiError(f"status must be one of {', '.join(STATUSES)}.", 422, "validation_error")
        if s == "closed" and not case.decision:
            raise ApiError("Record a decision to close the case.", 409, "decision_required")
        if s != case.status:
            _event(case, user, "status_changed", case.status, s)
            if case.status == "closed" and s != "closed":
                case.closed_at = None
            case.status = s
    if "priority" in payload:
        if payload["priority"] not in PRIORITIES:
            raise ApiError("Invalid priority.", 422, "validation_error")
        if payload["priority"] != case.priority:
            _event(case, user, "priority_changed", case.priority, payload["priority"])
            case.priority = payload["priority"]
    if "assigned_to" in payload:
        uid = _check_user(payload["assigned_to"])
        if uid != case.assigned_to:
            _event(case, user, "assigned", user_label(case.assigned_to), user_label(uid))
            case.assigned_to = uid
    if "due_date" in payload:
        case.due_date = date.fromisoformat(payload["due_date"][:10]) if payload["due_date"] else None
        _event(case, user, "due_date_set", None, case.due_date)
    if "summary" in payload:
        case.summary = (payload["summary"] or "")[:5000]
        _event(case, user, "summary_updated")
    audit("case.update", "case", cid, {k: payload[k] for k in payload if k != "summary"})
    db.session.commit()
    return get_case(cid)


def decide(cid: int, user, decision: str, rationale: str) -> dict:
    case = _open_case(cid)
    if decision not in DECISIONS:
        raise ApiError(f"decision must be one of {', '.join(DECISIONS)}.", 422, "validation_error")
    if len((rationale or "").strip()) < 20:
        raise ApiError("A decision rationale of at least 20 characters is required.", 422, "validation_error")
    case.decision, case.decision_rationale = decision, rationale.strip()[:5000]
    case.decided_by, case.decided_at = user.id, utcnow()
    _event(case, user, "decision_recorded", None, decision)
    _event(case, user, "status_changed", case.status, "closed")
    case.status, case.closed_at = "closed", utcnow()
    target = {"false_positive": ("closed_false_positive", "closed_false_positive"),
              "no_further_action": ("closed_not_suspicious", "closed_inconclusive"),
              "escalate_for_regulatory_reporting_review": ("closed_suspicious", "closed_confirmed")}.get(decision)
    if target:
        for link in case.links:
            if link.object_type == "aml_alert":
                a = db.session.get(AMLAlert, link.object_id)
                if a:
                    a.status = target[0]
            elif link.object_type == "fraud_alert":
                a = db.session.get(FraudAlert, link.object_id)
                if a:
                    a.status = target[1]
    audit("case.decision", "case", cid, {"decision": decision})
    db.session.commit()
    return get_case(cid)


def _resolve(link: CaseLink) -> dict:
    obj = db.session.get(LINK_TYPES[link.object_type], link.object_id)
    if obj is None:
        return {"summary": "record no longer exists"}
    if link.object_type == "aml_alert":
        return {"summary": f"{obj.rule_code} {obj.rule_name} - score {obj.score:.0f}, {obj.total_amount:,.2f}",
                "status": obj.status}
    if link.object_type == "fraud_alert":
        return {"summary": f"Fraud score {obj.score:.0f} ({obj.priority}) - {', '.join(i['code'] for i in (obj.indicators or []))}",
                "status": obj.status}
    if link.object_type == "transaction":
        return {"summary": f"{obj.external_id}: {obj.amount:,.2f} {obj.currency} on {obj.timestamp:%Y-%m-%d %H:%M} via {obj.channel}"}
    if link.object_type == "screening_result":
        return {"summary": f"Screening '{obj.query_name}': {obj.status} (top score {obj.top_score})", "status": obj.disposition}
    return {"summary": f"{obj.name} - risk {obj.risk_category or 'unscored'}"}


def get_case(cid: int) -> dict:
    c = get_or_404(InvestigationCase, cid, "Case")
    return {"id": c.id, "case_ref": c.case_ref, "title": c.title, "case_type": c.case_type, "priority": c.priority,
            "status": c.status, "summary": c.summary, "customer": {"id": c.customer.id, "name": c.customer.name,
                                                                   "risk_category": c.customer.risk_category,
                                                                   "is_synthetic": c.customer.is_synthetic} if c.customer else None,
            "assigned_to": user_label(c.assigned_to), "assigned_to_id": c.assigned_to, "created_by": user_label(c.created_by),
            "created_at": c.created_at, "updated_at": c.updated_at, "due_date": c.due_date, "closed_at": c.closed_at,
            "decision": c.decision, "decision_label": DECISIONS.get(c.decision), "decision_rationale": c.decision_rationale,
            "decided_by": user_label(c.decided_by), "decided_at": c.decided_at,
            "notes": [{"id": n.id, "author": n.author.username if n.author else None, "body": n.body, "created_at": n.created_at}
                      for n in c.notes],
            "links": [{"id": lk.id, "object_type": lk.object_type, "object_id": lk.object_id, "note": lk.note,
                       "added_at": lk.added_at, **_resolve(lk)} for lk in c.links],
            "events": [{"event_type": e.event_type, "from": e.from_value, "to": e.to_value, "actor": e.actor.username if e.actor else None,
                        "created_at": e.created_at, "details": e.details} for e in c.events]}


def list_cases(page, per_page, status=None, priority=None, case_type=None, assigned_to=None):
    q = select(InvestigationCase)
    if status:
        q = q.where(InvestigationCase.status == status)
    if priority:
        q = q.where(InvestigationCase.priority == priority)
    if case_type:
        q = q.where(InvestigationCase.case_type == case_type)
    if assigned_to:
        q = q.where(InvestigationCase.assigned_to == int(assigned_to))
    p = db.paginate(q.order_by(InvestigationCase.id.desc()), page=page, per_page=per_page, error_out=False)
    return [{"id": c.id, "case_ref": c.case_ref, "title": c.title, "case_type": c.case_type, "priority": c.priority,
             "status": c.status, "customer": c.customer.name if c.customer else None, "assigned_to": user_label(c.assigned_to),
             "created_at": c.created_at, "updated_at": c.updated_at, "decision": c.decision, "links": len(c.links)}
            for c in p.items], p


def stats() -> dict:
    by_status = dict(db.session.execute(select(InvestigationCase.status, func.count(InvestigationCase.id))
                                        .group_by(InvestigationCase.status)).all())
    by_type = dict(db.session.execute(select(InvestigationCase.case_type, func.count(InvestigationCase.id))
                                      .where(InvestigationCase.status != "closed").group_by(InvestigationCase.case_type)).all())
    return {"by_status": by_status, "open_by_type": by_type, "open": sum(v for k, v in by_status.items() if k != "closed"),
            "total": sum(by_status.values()), "statuses": STATUSES, "decisions": DECISIONS, "priorities": PRIORITIES}
