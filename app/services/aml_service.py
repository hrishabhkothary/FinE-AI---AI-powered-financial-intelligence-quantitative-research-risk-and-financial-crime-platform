"""AML transaction monitoring, alerting, entity risk scoring and customer profiles."""
from __future__ import annotations

import time
from collections import Counter, defaultdict
from datetime import timedelta

from sqlalchemy import func, or_, select

from ..engines.aml.rules import RULE_META, Tx, merged_config, run_rules
from ..engines.aml.scoring import score_entity
from ..engines.quantitative.mathx import round_or_none
from ..extensions import db
from ..models import (Account, AMLAlert, CaseLink, Customer, DetectionRun, FraudAlert, InvestigationCase,
                      ScreeningResult, Transaction, utcnow)
from ..utilities.http import ApiError
from .common import audit, get_or_404, get_setting, set_setting, user_label

ALERT_STATUSES = ["new", "in_review", "escalated", "closed_suspicious", "closed_not_suspicious", "closed_false_positive"]
MAX_TX = 1_000_000


def get_config() -> dict:
    cfg = merged_config(get_setting("aml_config", {}))
    cfg["high_risk_jurisdiction"]["countries"] = get_setting("high_risk_countries", cfg["high_risk_jurisdiction"]["countries"])
    return cfg


def set_config(values: dict, user) -> dict:
    cfg = get_config()
    for rule, params in (values or {}).items():
        if rule not in cfg or not isinstance(params, dict):
            raise ApiError(f"Unknown AML rule '{rule}'.", 422, "validation_error")
        for k, v in params.items():
            if k not in cfg[rule]:
                raise ApiError(f"Unknown parameter '{rule}.{k}'.", 422, "validation_error")
            cur = cfg[rule][k]
            if isinstance(cur, bool):
                v = bool(v)
            elif isinstance(cur, (int, float)):
                try:
                    v = float(v)
                except (TypeError, ValueError):
                    raise ApiError(f"'{rule}.{k}' must be numeric.", 422, "validation_error")
                if v < 0:
                    raise ApiError(f"'{rule}.{k}' must be non-negative.", 422, "validation_error")
            elif isinstance(cur, list):
                v = [str(x).strip().upper()[:3] for x in (v if isinstance(v, list) else str(v).split(",")) if str(x).strip()]
            cfg[rule][k] = v
    set_setting("aml_config", cfg, user.id)
    if "high_risk_jurisdiction" in (values or {}) and "countries" in values["high_risk_jurisdiction"]:
        set_setting("high_risk_countries", cfg["high_risk_jurisdiction"]["countries"], user.id)
    audit("aml.config", "settings", "aml_config", {"rules": list((values or {}).keys())})
    db.session.commit()
    return cfg


def _priority(score: float, amount: float) -> str:
    if score >= 80 and amount >= 50_000:
        return "critical"
    if score >= 70:
        return "high"
    if score >= 50:
        return "medium"
    return "low"


def run_monitoring(user, dataset: str = "synthetic_aml") -> dict:
    t0 = time.perf_counter()
    cfg = get_config()
    run = DetectionRun(run_type="aml", dataset_key=dataset, parameters=cfg, triggered_by=user.id)
    db.session.add(run)
    db.session.commit()
    q = (select(Transaction.id, Transaction.timestamp, Transaction.amount, Transaction.from_account_id,
                Transaction.to_account_id, Transaction.channel, Transaction.counterparty_country, Transaction.origin_country,
                Transaction.counterparty_name, Transaction.label, Transaction.label_kind, Transaction.typology)
         .where(Transaction.dataset_key == dataset).order_by(Transaction.timestamp).limit(MAX_TX))
    txs, truth = [], {}
    for r in db.session.execute(q.execution_options(yield_per=20_000)):
        txs.append(Tx(r.id, r.timestamp, r.amount, r.from_account_id, r.to_account_id, r.channel,
                      r.counterparty_country, r.origin_country, r.counterparty_name))
        if r.label and r.label_kind == "laundering":
            truth[r.id] = r.typology or "laundering"
    if not txs:
        raise ApiError(f"No transactions for dataset '{dataset}'.", 409, "no_data")
    acct_cust = {}
    declared = {}
    for a_id, c_id, vol in db.session.execute(select(Account.id, Account.customer_id, Customer.declared_monthly_volume)
                                              .join(Customer, Account.customer_id == Customer.id)):
        acct_cust[a_id] = c_id
        if vol:
            declared[a_id] = vol
    res = run_rules(txs, cfg, declared)
    created = updated = 0
    keys = []
    for h in res["hits"]:
        key = f"{h['rule_code']}|{h['account_id']}|{h['window_start']:%Y%m%d%H}"
        keys.append(key)
    existing = {a.dedupe_key: a for a in db.session.execute(select(AMLAlert).where(AMLAlert.dedupe_key.in_(keys))).scalars()} if keys else {}
    for h, key in zip(res["hits"], keys):
        payload = dict(run_id=run.id, rule_code=h["rule_code"], rule_name=h["rule_name"], account_id=h["account_id"],
                       customer_id=acct_cust.get(h["account_id"]), score=h["score"],
                       priority=_priority(h["score"], h["total_amount"]), window_start=h["window_start"],
                       window_end=h["window_end"], total_amount=h["total_amount"], transaction_count=len(h["transaction_ids"]),
                       transaction_ids=h["transaction_ids"][:500], evidence=h["evidence"], explanation=h["explanation"])
        a = existing.get(key)
        if a is None:
            db.session.add(AMLAlert(dedupe_key=key, status="new", **payload))
            existing[key] = True
            created += 1
        elif a is not True:
            for k, v in payload.items():
                setattr(a, k, v)
            updated += 1
    db.session.commit()
    rescored = rescore_customers()
    evaluation = None
    if truth:
        alerted_tx = set()
        alerts_with_truth = 0
        for h in res["hits"]:
            ids = set(h["transaction_ids"])
            alerted_tx |= ids
            if ids & set(truth):
                alerts_with_truth += 1
        by_typ = defaultdict(lambda: [0, 0])
        for tid, typ in truth.items():
            by_typ[typ][0] += 1
            if tid in alerted_tx:
                by_typ[typ][1] += 1
        evaluation = {"labelled_transactions": len(truth),
                      "transaction_recall": round_or_none(sum(v[1] for v in by_typ.values()) / len(truth), 4),
                      "alert_precision": round_or_none(alerts_with_truth / len(res["hits"]), 4) if res["hits"] else None,
                      "by_typology": {k: {"labelled": v[0], "detected": v[1], "recall": round_or_none(v[1] / v[0], 4)}
                                      for k, v in sorted(by_typ.items())},
                      "note": "Measured against SYNTHETIC injected typologies - indicative of rule coverage only."}
    stats = {"transactions_monitored": len(txs), "hits": len(res["hits"]), "alerts_created": created,
             "alerts_updated": updated, "by_rule": {RULE_META[k][0]: v for k, v in res["counts"].items()},
             "customers_rescored": rescored, "evaluation": evaluation, "seconds": round(time.perf_counter() - t0, 2)}
    run.stats, run.status, run.finished_at = stats, "completed", utcnow()
    audit("aml.run", "detection_run", run.id, {"dataset": dataset, "alerts_created": created})
    db.session.commit()
    return {"run_id": run.id, **stats}


def rescore_customers() -> int:
    now = utcnow()
    hr = get_setting("high_risk_countries", [])
    alerts = defaultdict(list)
    for a in db.session.execute(select(AMLAlert).where(AMLAlert.customer_id.is_not(None),
                                                       AMLAlert.status != "closed_false_positive")).scalars():
        alerts[a.customer_id].append({"score": a.score, "window_end": a.window_end})
    confirmed = Counter(c for (c,) in db.session.execute(select(InvestigationCase.customer_id).where(
        InvestigationCase.decision == "escalate_for_regulatory_reporting_review")))
    n = 0
    for c in db.session.execute(select(Customer)).scalars():
        r = score_entity({"kyc_risk": c.kyc_risk, "country": c.country, "pep": c.pep, "industry": c.industry},
                         alerts.get(c.id, []), now, hr, confirmed.get(c.id, 0))
        c.risk_score, c.risk_category, c.risk_components, c.last_scored_at = r["score"], r["category"], r["components"], now
        n += 1
    db.session.commit()
    return n


def alert_dict(a: AMLAlert, detail: bool = False) -> dict:
    d = {"id": a.id, "rule_code": a.rule_code, "rule_name": a.rule_name, "score": a.score, "priority": a.priority,
         "status": a.status, "customer_id": a.customer_id, "customer_name": a.customer.name if a.customer else None,
         "account": a.account.account_ref if a.account else None, "window_start": a.window_start,
         "window_end": a.window_end, "total_amount": a.total_amount, "transaction_count": a.transaction_count,
         "created_at": a.created_at, "explanation": a.explanation,
         "is_synthetic": a.customer.is_synthetic if a.customer else None}
    if detail:
        txs = db.session.execute(select(Transaction).where(Transaction.id.in_((a.transaction_ids or [])[:100]))
                                 .order_by(Transaction.timestamp)).scalars().all()
        d.update({"evidence": a.evidence, "review_note": a.review_note, "reviewed_by": user_label(a.reviewed_by),
                  "assigned_to": user_label(a.assigned_to),
                  "transactions": [{"id": t.id, "external_id": t.external_id, "timestamp": t.timestamp, "amount": t.amount,
                                    "channel": t.channel, "from": t.from_account.account_ref if t.from_account else None,
                                    "to": t.to_account.account_ref if t.to_account else None,
                                    "counterparty": t.counterparty_name, "counterparty_country": t.counterparty_country,
                                    "typology_label": t.typology} for t in txs],
                  "disclaimer": "An AML alert is a lead for investigation by a qualified analyst - not a finding of money laundering."})
    return d


def list_alerts(page, per_page, status=None, priority=None, rule=None, customer_id=None):
    q = select(AMLAlert)
    if status:
        q = q.where(AMLAlert.status == status)
    if priority:
        q = q.where(AMLAlert.priority == priority)
    if rule:
        q = q.where(AMLAlert.rule_code == rule)
    if customer_id:
        q = q.where(AMLAlert.customer_id == customer_id)
    p = db.paginate(q.order_by(AMLAlert.score.desc(), AMLAlert.id.desc()), page=page, per_page=per_page, error_out=False)
    return [alert_dict(a) for a in p.items], p


def get_alert(aid: int) -> dict:
    return alert_dict(get_or_404(AMLAlert, aid, "AML alert"), detail=True)


def update_alert(aid: int, user, status=None, note=None, assign_to=None) -> dict:
    a = get_or_404(AMLAlert, aid, "AML alert")
    if status:
        if status not in ALERT_STATUSES:
            raise ApiError(f"status must be one of {', '.join(ALERT_STATUSES)}.", 422, "validation_error")
        audit("aml.alert_status", "aml_alert", aid, {"from": a.status, "to": status})
        a.status = status
    if note:
        a.review_note = (a.review_note + "\n" if a.review_note else "") + f"[{utcnow():%Y-%m-%d %H:%M} {user.username}] {note[:2000]}"
    if assign_to is not None:
        a.assigned_to = assign_to or None
    a.reviewed_by = user.id
    db.session.commit()
    return alert_dict(a, detail=True)


def list_customers(page, per_page, category=None, search=None):
    q = select(Customer)
    if category:
        q = q.where(Customer.risk_category == category)
    if search:
        like = f"%{search.strip()[:60]}%"
        q = q.where(or_(Customer.name.ilike(like), Customer.external_ref.ilike(like)))
    p = db.paginate(q.order_by(Customer.risk_score.desc().nullslast(), Customer.id), page=page, per_page=per_page,
                    error_out=False)
    counts = dict(db.session.execute(select(AMLAlert.customer_id, func.count(AMLAlert.id))
                                     .where(AMLAlert.customer_id.in_([c.id for c in p.items])).group_by(AMLAlert.customer_id)).all())
    return [{"id": c.id, "external_ref": c.external_ref, "name": c.name, "entity_type": c.entity_type, "country": c.country,
             "industry": c.industry, "pep": c.pep, "kyc_risk": c.kyc_risk, "risk_score": c.risk_score,
             "risk_category": c.risk_category, "alerts": counts.get(c.id, 0), "is_synthetic": c.is_synthetic}
            for c in p.items], p


def customer_profile(cid: int) -> dict:
    c = get_or_404(Customer, cid, "Customer")
    acct_ids = [a.id for a in c.accounts]
    txq = select(Transaction).where(or_(Transaction.from_account_id.in_(acct_ids), Transaction.to_account_id.in_(acct_ids)))
    recent = db.session.execute(txq.order_by(Transaction.timestamp.desc()).limit(40)).scalars().all()
    last_ts = recent[0].timestamp if recent else None
    monthly = defaultdict(lambda: {"inflow": 0.0, "outflow": 0.0, "count": 0})
    cps = Counter()
    if last_ts:
        for t in db.session.execute(txq.where(Transaction.timestamp >= last_ts - timedelta(days=180))).scalars():
            m = f"{t.timestamp:%Y-%m}"
            if t.to_account_id in acct_ids:
                monthly[m]["inflow"] += t.amount
                if t.from_account_id:
                    cps[("from", t.from_account_id)] += t.amount
            if t.from_account_id in acct_ids:
                monthly[m]["outflow"] += t.amount
                key = ("to", t.to_account_id) if t.to_account_id else ("to-ext", t.counterparty_name or "external")
                cps[key] += t.amount
            monthly[m]["count"] += 1
    top_cp = []
    for (direction, ref), amt in cps.most_common(10):
        label = ref
        if isinstance(ref, int):
            acc = db.session.get(Account, ref)
            label = f"{acc.account_ref} ({acc.customer.name})" if acc and acc.customer else str(ref)
        top_cp.append({"direction": direction, "counterparty": label, "amount": round(amt, 2)})
    aml_alerts = [alert_dict(a) for a in db.session.execute(select(AMLAlert).where(AMLAlert.customer_id == cid)
                                                            .order_by(AMLAlert.score.desc())).scalars()]
    fraud = db.session.execute(select(FraudAlert).join(Transaction, FraudAlert.transaction_id == Transaction.id)
                               .where(Transaction.from_account_id.in_(acct_ids))).scalars().all()
    cases = db.session.execute(select(InvestigationCase).where(InvestigationCase.customer_id == cid)).scalars().all()
    screens = db.session.execute(select(ScreeningResult).where(ScreeningResult.customer_id == cid)
                                 .order_by(ScreeningResult.id.desc()).limit(10)).scalars().all()
    return {"customer": {"id": c.id, "external_ref": c.external_ref, "name": c.name, "entity_type": c.entity_type,
                         "country": c.country, "industry": c.industry, "onboarding_date": c.onboarding_date,
                         "declared_monthly_volume": c.declared_monthly_volume, "pep": c.pep, "kyc_risk": c.kyc_risk,
                         "risk_score": c.risk_score, "risk_category": c.risk_category, "risk_components": c.risk_components,
                         "last_scored_at": c.last_scored_at, "is_synthetic": c.is_synthetic,
                         "source": "FinE AI synthetic generator" if c.is_synthetic else "imported"},
            "accounts": [{"id": a.id, "account_ref": a.account_ref, "type": a.account_type, "country": a.country,
                          "opened": a.opened_date, "status": a.status} for a in c.accounts],
            "monthly_activity": [{"month": k, **{kk: round(vv, 2) if isinstance(vv, float) else vv for kk, vv in v.items()}}
                                 for k, v in sorted(monthly.items())],
            "top_counterparties": top_cp,
            "recent_transactions": [{"id": t.id, "timestamp": t.timestamp, "amount": t.amount, "channel": t.channel,
                                     "direction": "in" if t.to_account_id in acct_ids else "out",
                                     "counterparty": t.counterparty_name, "counterparty_country": t.counterparty_country,
                                     "typology_label": t.typology} for t in recent],
            "aml_alerts": aml_alerts,
            "fraud_alerts": [{"id": f.id, "score": f.score, "priority": f.priority, "status": f.status} for f in fraud],
            "cases": [{"id": k.id, "case_ref": k.case_ref, "title": k.title, "status": k.status, "priority": k.priority}
                      for k in cases],
            "screening": [{"id": s.id, "status": s.status, "disposition": s.disposition, "top_score": s.top_score,
                           "screened_at": s.screened_at, "list_version": s.list_version} for s in screens]}


def stats() -> dict:
    by_status = dict(db.session.execute(select(AMLAlert.status, func.count(AMLAlert.id)).group_by(AMLAlert.status)).all())
    by_rule = dict(db.session.execute(select(AMLAlert.rule_code, func.count(AMLAlert.id)).group_by(AMLAlert.rule_code)).all())
    by_prio = dict(db.session.execute(select(AMLAlert.priority, func.count(AMLAlert.id)).where(
        AMLAlert.status.in_(["new", "in_review", "escalated"])).group_by(AMLAlert.priority)).all())
    cats = dict(db.session.execute(select(Customer.risk_category, func.count(Customer.id)).group_by(Customer.risk_category)).all())
    last = db.session.execute(select(DetectionRun).where(DetectionRun.run_type == "aml").order_by(DetectionRun.id.desc())).scalars().first()
    return {"by_status": by_status, "by_rule": by_rule, "open_by_priority": by_prio, "total": sum(by_status.values()),
            "open": sum(v for k, v in by_status.items() if not k.startswith("closed")), "customers_by_risk": cats,
            "rules": [{"code": v[0], "name": v[1], "key": k} for k, v in RULE_META.items()],
            "last_run": {"id": last.id, "finished_at": last.finished_at, "stats": last.stats} if last else None,
            "datasets": [{"key": k, "rows": n} for k, n in db.session.execute(
                select(Transaction.dataset_key, func.count(Transaction.id)).group_by(Transaction.dataset_key)).all()]}
