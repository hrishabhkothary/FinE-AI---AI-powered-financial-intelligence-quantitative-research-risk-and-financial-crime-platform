"""Sanctions / watchlist screening with explicit, non-ambiguous outcome states.

Outcome (``status``):            Analyst disposition (potential matches only):
  potential_match                  unresolved (default) | confirmed_match | reviewed_non_match
  no_potential_match  -> NOT a clearance; only means no list entry scored above the threshold
  screening_error     -> the screening itself failed; the name has NOT been screened
  source_unavailable  -> no list loaded / list unusable; the name has NOT been screened
"""
from __future__ import annotations

import threading
from datetime import datetime

from sqlalchemy import func, or_, select

from ..engines.screening.matching import WatchlistIndex
from ..extensions import db
from ..models import Customer, ScreeningResult, WatchlistEntry, utcnow
from ..utilities.http import ApiError
from .common import audit, get_or_404, get_setting, user_label

DISPOSITIONS = ("unresolved", "confirmed_match", "reviewed_non_match")
STALE_DAYS = 7
_LOCK = threading.Lock()
_CACHE: dict = {"version": None, "index": None}

INTERPRETATION = {
    "potential_match": "Potential match - requires analyst review. Not a confirmed match.",
    "no_potential_match": "No list entry scored above the threshold. This is NOT a clearance and not proof that the "
                          "person/entity is free from sanctions or financial-crime risk.",
    "screening_error": "Screening failed - the name has NOT been screened. Retry or escalate.",
    "source_unavailable": "No sanctions list is loaded - the name has NOT been screened. Load the OFAC list first.",
}


def invalidate_index() -> None:
    with _LOCK:
        _CACHE.update(version=None, index=None)


def _index():
    ver = (get_setting("watchlist_version", {}) or {}).get("ofac_sdn")
    if not ver:
        return None, None
    with _LOCK:
        if _CACHE["version"] != ver or _CACHE["index"] is None:
            idx = WatchlistIndex(ver)
            q = select(WatchlistEntry.id, WatchlistEntry.uid, WatchlistEntry.name, WatchlistEntry.entry_type,
                       WatchlistEntry.programs, WatchlistEntry.normalized_names).where(WatchlistEntry.source_key == "ofac_sdn")
            for r in db.session.execute(q.execution_options(yield_per=5000)):
                idx.add(r.id, list(r.normalized_names or []), {"uid": r.uid, "name": r.name, "entry_type": r.entry_type,
                                                               "programs": r.programs})
            _CACHE.update(version=ver, index=idx)
        return _CACHE["index"], ver


def status() -> dict:
    info = get_setting("watchlist_version", {}) or {}
    n = db.session.scalar(select(func.count(WatchlistEntry.id)).where(WatchlistEntry.source_key == "ofac_sdn")) or 0
    loaded_at = info.get("loaded_at")
    age = None
    if loaded_at:
        age = (utcnow() - datetime.fromisoformat(loaded_at.rstrip("Z"))).days
    return {"loaded": n > 0, "entries": n, "version": info.get("ofac_sdn"), "loaded_at": loaded_at, "age_days": age,
            "stale": age is not None and age > STALE_DAYS, "threshold": get_setting("screening_threshold", 0.88),
            "lists": ["OFAC SDN (U.S. Treasury)"],
            "not_covered": ["EU consolidated list", "UK sanctions list", "UN Security Council list", "OFAC non-SDN lists",
                            "PEP and adverse-media sources"]}


def screen(user, name: str, entity_type: str | None = None, customer_id: int | None = None,
           threshold: float | None = None, persist: bool = True) -> dict:
    name = (name or "").strip()
    if not name or len(name) > 300:
        raise ApiError("Provide a name between 1 and 300 characters.", 422, "validation_error")
    thr = float(threshold if threshold is not None else get_setting("screening_threshold", 0.88))
    if not 0.7 <= thr <= 1.0:
        raise ApiError("threshold must be between 0.70 and 1.00.", 422, "validation_error")
    matches, err, ver = [], None, None
    st = status()
    try:
        idx, ver = _index()
        if idx is None:
            outcome = "source_unavailable"
        else:
            matches = idx.screen(name, thr, limit=10)
            for m in matches:
                if entity_type and m.get("entry_type") and entity_type != m["entry_type"] and not (
                        entity_type == "business" and m["entry_type"] == "entity"):
                    m["note"] = f"entry type '{m['entry_type']}' differs from query type '{entity_type}'"
            outcome = "potential_match" if matches else "no_potential_match"
    except Exception as exc:  # recorded as an error state - never silently treated as "no hit"
        outcome, err = "screening_error", f"{type(exc).__name__}: {exc}"
    res = {"query_name": name, "query_type": entity_type, "status": outcome, "threshold": thr,
           "top_score": matches[0]["score"] if matches else None, "matches": matches, "list_version": ver,
           "list_loaded_at": st.get("loaded_at"), "list_stale": st.get("stale"), "interpretation": INTERPRETATION[outcome],
           "disposition": "unresolved" if outcome == "potential_match" else None, "error": err,
           "lists_checked": st["lists"] if outcome in ("potential_match", "no_potential_match") else [],
           "screened_at": utcnow()}
    if persist:
        row = ScreeningResult(query_name=name, query_type=entity_type, customer_id=customer_id, source_key="ofac_sdn",
                              list_version=ver, threshold=thr, status=outcome, top_score=res["top_score"],
                              matches=matches, disposition=res["disposition"], error_message=err,
                              screened_by=getattr(user, "id", None),
                              list_loaded_at=datetime.fromisoformat(st["loaded_at"].rstrip("Z")) if st.get("loaded_at") else None)
        db.session.add(row)
        db.session.flush()
        res["id"] = row.id
        audit("screening.screen", "screening_result", row.id, {"status": outcome, "matches": len(matches)})
        db.session.commit()
    return res


def batch_screen_customers(user, threshold: float | None = None) -> dict:
    counts = {k: 0 for k in INTERPRETATION}
    customers = db.session.execute(select(Customer)).scalars().all()
    for c in customers:
        r = screen(user, c.name, c.entity_type, c.id, threshold)
        counts[r["status"]] += 1
    audit("screening.batch", "customers", None, counts, commit=True)
    return {"screened": len(customers), "outcomes": counts,
            "note": "Potential matches require analyst disposition. 'No potential match' is not a clearance."}


def result_dict(r: ScreeningResult) -> dict:
    return {"id": r.id, "query_name": r.query_name, "query_type": r.query_type, "customer_id": r.customer_id,
            "customer_name": r.customer.name if r.customer else None, "status": r.status, "disposition": r.disposition,
            "top_score": r.top_score, "matches": r.matches, "threshold": r.threshold, "list_version": r.list_version,
            "list_loaded_at": r.list_loaded_at, "screened_at": r.screened_at, "screened_by": user_label(r.screened_by),
            "disposition_by": user_label(r.disposition_by), "disposition_at": r.disposition_at,
            "disposition_note": r.disposition_note, "error_message": r.error_message,
            "interpretation": INTERPRETATION.get(r.status)}


def results(page, per_page, status_f=None, disposition=None):
    q = select(ScreeningResult)
    if status_f:
        q = q.where(ScreeningResult.status == status_f)
    if disposition:
        q = q.where(ScreeningResult.disposition == disposition)
    p = db.paginate(q.order_by(ScreeningResult.id.desc()), page=page, per_page=per_page, error_out=False)
    return [result_dict(r) for r in p.items], p


def set_disposition(rid: int, user, disposition: str, note: str) -> dict:
    r = get_or_404(ScreeningResult, rid, "Screening result")
    if r.status != "potential_match":
        raise ApiError("Only potential matches can be dispositioned.", 409, "invalid_state")
    if disposition not in DISPOSITIONS:
        raise ApiError(f"disposition must be one of {', '.join(DISPOSITIONS)}.", 422, "validation_error")
    if disposition != "unresolved" and len((note or "").strip()) < 10:
        raise ApiError("A rationale of at least 10 characters is required for a disposition.", 422, "validation_error")
    old = r.disposition
    r.disposition, r.disposition_note, r.disposition_by, r.disposition_at = disposition, (note or "")[:2000], user.id, utcnow()
    audit("screening.disposition", "screening_result", rid, {"from": old, "to": disposition})
    db.session.commit()
    return result_dict(r)


def search_watchlist(q: str, page: int, per_page: int):
    stmt = select(WatchlistEntry).where(WatchlistEntry.source_key == "ofac_sdn")
    if q:
        like = f"%{q.strip()[:80]}%"
        stmt = stmt.where(or_(WatchlistEntry.name.ilike(like), WatchlistEntry.programs.ilike(like)))
    p = db.paginate(stmt.order_by(WatchlistEntry.name), page=page, per_page=per_page, error_out=False)
    return [{"id": e.id, "uid": e.uid, "name": e.name, "type": e.entry_type, "programs": e.programs,
             "aliases": (e.aliases or [])[:8], "remarks": (e.remarks or "")[:300]} for e in p.items], p
