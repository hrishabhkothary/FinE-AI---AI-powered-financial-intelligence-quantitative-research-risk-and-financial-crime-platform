"""Fraud detection runs, alert management and evaluation."""
from __future__ import annotations

import math
import time
from collections import Counter
from datetime import timedelta

from flask import current_app
from sqlalchemy import func, select

from ..engines.fraud.detector import (BehaviouralFraudEngine, combine_score, explain, merged_config, priority_for)
from ..engines.prediction import metrics as pm
from ..engines.prediction.models import RobustZAnomaly, make_model, sklearn_status
from ..engines.quantitative.mathx import rank_percentile, round_or_none
from ..extensions import db
from ..models import Account, Customer, DetectionRun, FraudAlert, ModelVersion, Transaction, utcnow
from ..utilities.http import ApiError
from .common import audit, get_or_404, get_setting, set_setting, user_label

ALERT_STATUSES = ["new", "in_review", "escalated", "closed_confirmed", "closed_false_positive", "closed_inconclusive"]
MAX_TX_NUMPY, MAX_TX_PURE = 150_000, 40_000


def get_config() -> dict:
    return merged_config(get_setting("fraud_config", {}))


def set_config(values: dict, user) -> dict:
    cfg = get_config()
    for k, v in (values or {}).items():
        if k not in cfg:
            raise ApiError(f"Unknown fraud setting '{k}'.", 422, "validation_error")
        if isinstance(cfg[k], (int, float)) and not isinstance(cfg[k], bool):
            try:
                v = float(v)
            except (TypeError, ValueError):
                raise ApiError(f"'{k}' must be numeric.", 422, "validation_error")
            if v < 0 or v > 1e9:
                raise ApiError(f"'{k}' is out of range.", 422, "validation_error")
        cfg[k] = v
    set_setting("fraud_config", cfg, user.id)
    audit("fraud.config", "settings", "fraud_config", {"changed": list((values or {}).keys())})
    db.session.commit()
    return cfg


def datasets() -> list[dict]:
    return [{"key": k, "rows": n, "labelled": int(lab or 0)} for k, n, lab in db.session.execute(
        select(Transaction.dataset_key, func.count(Transaction.id), func.sum(Transaction.label))
        .group_by(Transaction.dataset_key)).all()]


def run_detection(user, dataset: str, use_model: bool = True, days: int | None = None) -> dict:
    t0 = time.perf_counter()
    cfg = get_config()
    use_np = sklearn_status()["available"]
    cap = MAX_TX_NUMPY if use_np else MAX_TX_PURE
    base = select(Transaction).where(Transaction.dataset_key == dataset)
    total = db.session.scalar(select(func.count(Transaction.id)).where(Transaction.dataset_key == dataset))
    if not total:
        raise ApiError(f"No transactions for dataset '{dataset}'.", 409, "no_data")
    last_ts = db.session.scalar(select(func.max(Transaction.timestamp)).where(Transaction.dataset_key == dataset))
    start = last_ts - timedelta(days=days) if days else None
    if start is not None:
        base = base.where(Transaction.timestamp >= start)
    n = min(cap, db.session.scalar(select(func.count()).select_from(base.subquery())))
    q = base.order_by(Transaction.timestamp.desc(), Transaction.id.desc()).limit(n)
    sub = q.subquery()
    rows_q = select(sub).order_by(sub.c.timestamp, sub.c.id)
    schema = "ulb_pca_v1" if dataset == "ulb_creditcard" else "behavioural_v1"
    dim = 30 if schema == "ulb_pca_v1" else 12
    run = DetectionRun(run_type="fraud", dataset_key=dataset, triggered_by=user.id,
                       parameters={"use_model": use_model, "days": days, "max_transactions": cap, "config": cfg})
    db.session.add(run)
    db.session.commit()
    if use_np:
        import numpy as np

        F = np.zeros((n, dim), dtype="float32")
    else:
        F = []
    home = {a: c for a, c in db.session.execute(select(Account.id, Customer.country).join(Customer, Account.customer_id == Customer.id))}
    eng = BehaviouralFraudEngine(cfg)
    ids, points, inds, labels, has_actor = [], [], [], [], []
    for k, r in enumerate(db.session.execute(rows_q.execution_options(yield_per=10_000))):
        tx = r._asdict()
        tx["home_country"] = home.get(tx["from_account_id"])
        feats, indicators = eng.process(tx)
        if schema == "ulb_pca_v1":
            secs = (tx["timestamp"] - tx["timestamp"].replace(hour=0, minute=0, second=0, microsecond=0)).total_seconds()
            feats = list(tx["features"] or [0.0] * 28) + [math.log1p(tx["amount"]), secs / 3600.0]
        if use_np:
            F[k, :] = feats
        else:
            F.append(feats)
        ids.append(tx["id"])
        points.append(sum(i["points"] for i in indicators))
        inds.append(indicators)
        labels.append(1 if (tx["label"] and tx["label_kind"] == "fraud") else 0)
        has_actor.append(tx["from_account_id"] is not None or schema == "ulb_pca_v1")
    n = len(ids)
    if n == 0:
        raise ApiError("No transactions in the selected window.", 409, "no_data")
    # unsupervised anomaly component (fitted on this run's population)
    try:
        if use_np:
            an = make_model("anomaly", "isolation_forest")
            an.fit(F)
            raw = an.score(F)
            anomaly_method = "Isolation Forest (scikit-learn)"
        else:
            an = RobustZAnomaly().fit(F)
            raw = an.score(F)
            anomaly_method = "Robust z-score (pure Python)"
    except Exception as exc:  # degrade gracefully, but say so
        raw, anomaly_method = [0.0] * n, f"unavailable ({type(exc).__name__})"
    pct = rank_percentile(raw)
    # supervised component (only a model trained on the same dataset/feature schema is used)
    model_probs, model_name, model_id = None, None, None
    if use_model:
        mv = db.session.execute(select(ModelVersion).where(ModelVersion.task == "fraud_classification",
                                                           ModelVersion.status == "active", ModelVersion.subject == dataset)
                                .order_by(ModelVersion.id.desc())).scalars().first()
        if mv and (mv.extra or {}).get("feature_schema") == schema:
            from .ml_service import load_predictor

            try:
                model_probs = load_predictor(mv).predict_proba(F)
                model_name, model_id = f"{mv.name} v{mv.version}", mv.id
            except Exception as exc:
                model_name = f"model unavailable ({type(exc).__name__})"
    scores = []
    for k in range(n):
        mp = model_probs[k] if model_probs is not None and has_actor[k] else None
        scores.append(combine_score(points[k], pct[k], mp, cfg))
    thr = float(cfg["alert_threshold"])
    existing = {a.transaction_id: a for a in db.session.execute(select(FraudAlert).where(
        FraudAlert.transaction_id.in_([ids[k] for k in range(n) if scores[k] >= thr]))).scalars()} if n else {}
    created = updated = 0
    by_priority, by_indicator = Counter(), Counter()
    for k in range(n):
        if scores[k] < thr:
            continue
        mp = model_probs[k] if model_probs is not None and has_actor[k] else None
        prio = priority_for(scores[k], cfg)
        by_priority[prio] += 1
        for i in inds[k]:
            by_indicator[i["code"]] += 1
        methods = (["rules"] if inds[k] else []) + ["anomaly"] + (["supervised_model"] if mp is not None else [])
        payload = dict(score=scores[k], priority=prio, rule_points=points[k], anomaly_score=round(pct[k], 4),
                       model_probability=round_or_none(mp, 4), model_version_id=model_id if mp is not None else None,
                       detection_methods=methods, indicators=inds[k], run_id=run.id,
                       explanation=explain(inds[k], pct[k], mp, model_name))
        a = existing.get(ids[k])
        if a is None:
            db.session.add(FraudAlert(transaction_id=ids[k], status="new", **payload))
            created += 1
        else:
            for key, v in payload.items():
                setattr(a, key, v)  # analyst status/notes are preserved
            updated += 1
    db.session.commit()
    evaluation = None
    if sum(labels):
        alerted = [1 if s >= thr else 0 for s in scores]
        c = pm.confusion(labels, alerted)
        evaluation = {"labelled_frauds": sum(labels), "alerts": sum(alerted), "true_positives": c["tp"],
                      "precision": round_or_none(c["tp"] / (c["tp"] + c["fp"]) if c["tp"] + c["fp"] else None, 4),
                      "recall": round_or_none(c["tp"] / (c["tp"] + c["fn"]) if c["tp"] + c["fn"] else None, 4),
                      "pr_auc_of_scores": round_or_none(pm.average_precision(labels, scores), 4),
                      "roc_auc_of_scores": round_or_none(pm.roc_auc(labels, scores), 4),
                      "label_note": ("ULB research labels" if dataset == "ulb_creditcard" else "SYNTHETIC injected typology labels")
                      + ("; the run scores transactions that were also used to train the supervised model, so this is partly "
                         "in-sample - use the model card for held-out metrics" if model_probs is not None else "")}
    stats = {"transactions_scored": n, "alerts_created": created, "alerts_updated": updated,
             "alert_threshold": thr, "by_priority": dict(by_priority), "top_indicators": by_indicator.most_common(10),
             "anomaly_method": anomaly_method, "supervised_model": model_name or "none (train one in Predictive Intelligence)",
             "feature_schema": schema, "evaluation": evaluation, "seconds": round(time.perf_counter() - t0, 2),
             "window": {"from": None if start is None else start, "to": last_ts}}
    run.stats, run.status, run.finished_at = stats, "completed", utcnow()
    audit("fraud.run", "detection_run", run.id, {"dataset": dataset, "alerts_created": created})
    db.session.commit()
    return {"run_id": run.id, **stats}


def alert_dict(a: FraudAlert, detail: bool = False) -> dict:
    t = a.transaction
    d = {"id": a.id, "transaction_id": a.transaction_id, "external_id": t.external_id if t else None,
         "dataset": t.dataset_key if t else None, "timestamp": t.timestamp if t else None,
         "amount": t.amount if t else None, "currency": t.currency if t else None, "channel": t.channel if t else None,
         "score": a.score, "priority": a.priority, "status": a.status, "detection_methods": a.detection_methods,
         "indicators": [i["code"] for i in (a.indicators or [])], "created_at": a.created_at,
         "assigned_to": user_label(a.assigned_to), "is_synthetic": t.is_synthetic if t else None}
    if detail and t:
        acct = t.from_account
        cust = acct.customer if acct else None
        history = []
        if acct:
            history = [{"timestamp": h.timestamp, "amount": h.amount, "channel": h.channel, "merchant_category": h.merchant_category,
                        "origin_country": h.origin_country, "label": h.label}
                       for h in db.session.execute(select(Transaction).where(Transaction.from_account_id == acct.id,
                                                   Transaction.timestamp <= t.timestamp)
                                                   .order_by(Transaction.timestamp.desc()).limit(15)).scalars()]
        d.update({"indicators_detail": a.indicators, "explanation": a.explanation, "rule_points": a.rule_points,
                  "anomaly_percentile": a.anomaly_score, "model_probability": a.model_probability,
                  "model_version_id": a.model_version_id, "review_note": a.review_note,
                  "reviewed_by": user_label(a.reviewed_by), "updated_at": a.updated_at,
                  "transaction": {"merchant_category": t.merchant_category, "counterparty_name": t.counterparty_name,
                                  "counterparty_country": t.counterparty_country, "origin_country": t.origin_country,
                                  "account": acct.account_ref if acct else None, "label": t.label, "typology": t.typology},
                  "customer": {"id": cust.id, "name": cust.name, "country": cust.country, "risk_category": cust.risk_category}
                  if cust else None, "account_history": history,
                  "disclaimer": "A fraud score is a lead for human review, not proof of fraud or criminal activity."})
    return d


def list_alerts(page, per_page, status=None, priority=None, dataset=None, min_score=None):
    q = select(FraudAlert).join(Transaction, FraudAlert.transaction_id == Transaction.id)
    if status:
        q = q.where(FraudAlert.status == status)
    if priority:
        q = q.where(FraudAlert.priority == priority)
    if dataset:
        q = q.where(Transaction.dataset_key == dataset)
    if min_score is not None:
        q = q.where(FraudAlert.score >= min_score)
    p = db.paginate(q.order_by(FraudAlert.score.desc(), FraudAlert.id.desc()), page=page, per_page=per_page, error_out=False)
    return [alert_dict(a) for a in p.items], p


def get_alert(aid: int) -> dict:
    return alert_dict(get_or_404(FraudAlert, aid, "Fraud alert"), detail=True)


def update_alert(aid: int, user, status: str | None = None, note: str | None = None, assign_to: int | None = None) -> dict:
    a = get_or_404(FraudAlert, aid, "Fraud alert")
    if status:
        if status not in ALERT_STATUSES:
            raise ApiError(f"status must be one of {', '.join(ALERT_STATUSES)}.", 422, "validation_error")
        old = a.status
        a.status = status
        audit("fraud.alert_status", "fraud_alert", aid, {"from": old, "to": status})
    if note:
        a.review_note = (a.review_note + "\n" if a.review_note else "") + f"[{utcnow():%Y-%m-%d %H:%M} {user.username}] {note[:2000]}"
    if assign_to is not None:
        a.assigned_to = assign_to or None
    a.reviewed_by = user.id
    db.session.commit()
    return alert_dict(a, detail=True)


def stats() -> dict:
    by_status = dict(db.session.execute(select(FraudAlert.status, func.count(FraudAlert.id)).group_by(FraudAlert.status)).all())
    by_prio = dict(db.session.execute(select(FraudAlert.priority, func.count(FraudAlert.id)).where(
        FraudAlert.status.in_(["new", "in_review", "escalated"])).group_by(FraudAlert.priority)).all())
    last = db.session.execute(select(DetectionRun).where(DetectionRun.run_type == "fraud").order_by(DetectionRun.id.desc())).scalars().first()
    return {"by_status": by_status, "open_by_priority": by_prio, "total": sum(by_status.values()),
            "open": sum(v for k, v in by_status.items() if not k.startswith("closed")),
            "last_run": {"id": last.id, "dataset": last.dataset_key, "finished_at": last.finished_at, "stats": last.stats}
            if last else None, "datasets": datasets()}
