"""Predictive analytics: training workflows, model registry, predictions and monitoring.

Every reported metric is computed in this module on held-out data from the
stated evaluation procedure.  Time-series tasks use chronological splits with a
purge gap equal to the forecast horizon plus expanding-window walk-forward
validation; no random shuffling of time-ordered data.
"""
from __future__ import annotations

import json
import math
import platform
import random
import time
from datetime import date, timedelta
from pathlib import Path

from flask import current_app
from sqlalchemy import func, select

from ..engines.fraud.detector import BEHAVIOURAL_FEATURES, BehaviouralFraudEngine
from ..engines.prediction import features as pf
from ..engines.prediction import metrics as pm
from ..engines.prediction.models import (ALGORITHMS, ModelUnavailable, PureKMeans, PureLogistic, PureRidge, Scaler,
                                         available_algorithms, make_model, sklearn_status)
from ..engines.prediction.validation import (ValidationError, chronological_split, permutation_importance, take,
                                             walk_forward_splits)
from ..engines.quantitative.mathx import ewma_volatility, log_returns, max_drawdown, mean, quantile, round_or_none, stdev
from ..engines.risk import credit as cr
from ..engines.risk.var import beta as calc_beta
from ..extensions import db
from ..models import Account, CreditExposure, Customer, ModelVersion, Prediction, Transaction, utcnow
from ..utilities.http import ApiError
from . import market_service as ms
from .common import audit, get_or_404, get_setting

TASKS = {
    "return_forecast": {"label": "Next-period return estimation", "kind": "regression", "subject": "symbol",
                        "algorithms": ["ridge", "random_forest", "gradient_boosting"]},
    "volatility_forecast": {"label": "Volatility forecasting", "kind": "regression", "subject": "symbol",
                            "algorithms": ["har", "ewma", "random_forest", "gradient_boosting"]},
    "trend_classification": {"label": "Trend (direction) classification", "kind": "classification", "subject": "symbol",
                             "algorithms": ["logistic", "random_forest", "gradient_boosting"]},
    "regime_detection": {"label": "Market regime classification", "kind": "clustering", "subject": "symbol",
                         "algorithms": ["kmeans"]},
    "asset_risk_clustering": {"label": "Asset risk classification", "kind": "clustering", "subject": "universe",
                              "algorithms": ["kmeans"]},
    "fraud_classification": {"label": "Transaction fraud prediction", "kind": "classification", "subject": "dataset",
                             "algorithms": ["gradient_boosting", "random_forest", "logistic"]},
    "anomaly_detection": {"label": "Transaction anomaly detection", "kind": "anomaly", "subject": "dataset",
                          "algorithms": ["isolation_forest", "robust_z"]},
    "credit_pd": {"label": "Credit probability of default", "kind": "classification", "subject": "dataset",
                  "algorithms": ["logistic", "gradient_boosting", "random_forest"]},
}


def catalog() -> dict:
    sk = sklearn_status()
    algs = available_algorithms()
    tasks = []
    for key, t in TASKS.items():
        avail = []
        for a in t["algorithms"]:
            if a in ("har", "ewma"):
                avail.append({"key": a, "label": "HAR-RV regression" if a == "har" else "EWMA (RiskMetrics, lambda 0.94)",
                              "available": True})
            else:
                kind = "regression" if t["kind"] == "regression" else ("classification" if t["kind"] == "classification"
                                                                        else t["kind"])
                avail.append(next(x for x in algs[kind] if x["key"] == a))
        tasks.append({"key": key, "label": t["label"], "kind": t["kind"], "subject": t["subject"], "algorithms": avail})
    datasets = [{"key": k, "rows": n} for k, n in db.session.execute(
        select(Transaction.dataset_key, func.count(Transaction.id)).group_by(Transaction.dataset_key)).all()]
    return {"tasks": tasks, "scikit_learn": sk, "symbols": ms.symbols_with_data(investable_only=False, min_obs=300),
            "datasets": datasets, "credit_exposures": db.session.scalar(select(func.count(CreditExposure.id)))}


def _lib_versions() -> dict:
    v = {"python": platform.python_version(), "backend": "pure-python"}
    sk = sklearn_status()
    if sk["available"]:
        v.update({"scikit-learn": sk["version"], "numpy": sk["numpy"]})
    return v


def _next_version(name: str) -> int:
    return (db.session.scalar(select(func.max(ModelVersion.version)).where(ModelVersion.name == name)) or 0) + 1


def _save_artifact(mv: ModelVersion, model) -> None:
    if getattr(model, "backend", "") == "scikit-learn":
        import joblib

        d = Path(current_app.config["MODEL_DIR"])
        d.mkdir(parents=True, exist_ok=True)
        fname = f"model_{mv.id}.joblib"
        joblib.dump(model.est, d / fname)
        mv.artifact_path = fname
    elif hasattr(model, "state"):
        mv.extra = {**(mv.extra or {}), "state": model.state()}


def load_predictor(mv: ModelVersion):
    """Reload a stored model. Only files written by FinE AI inside MODEL_DIR are ever deserialised."""
    if mv.artifact_path:
        import joblib

        from ..engines.prediction.models import SklearnModel

        base = Path(current_app.config["MODEL_DIR"]).resolve()
        path = (base / mv.artifact_path).resolve()
        if base not in path.parents or not path.name.startswith("model_") or not path.exists():
            raise ApiError("Model artifact missing or outside the model directory.", 409, "artifact_missing")
        m = SklearnModel.__new__(SklearnModel)
        m.est = joblib.load(path)
        m.kind, m.algorithm, m.params, m.seed = mv.task, mv.algorithm, mv.params or {}, 42
        return m
    st = (mv.extra or {}).get("state")
    if not st:
        raise ApiError("This model has no stored state for inference.", 409, "artifact_missing")
    if st["type"] == "PureRidge":
        m = PureRidge(st["alpha"])
    elif st["type"] == "PureLogistic":
        m = PureLogistic(st["l2"])
    else:
        raise ApiError("Unsupported stored model state.", 409, "artifact_missing")
    m.intercept, m.coef = st["intercept"], st["coef"]
    m.scaler = Scaler()
    m.scaler.means, m.scaler.sds = st["means"], st["sds"]
    return m


def _new_model(kind: str, algorithm: str, params: dict | None = None):
    try:
        return make_model(kind, algorithm, params or {})
    except ModelUnavailable as exc:
        raise ApiError(str(exc), 422, "model_unavailable")


def _business_days_after(d: date, n: int) -> date:
    k = 0
    while n > 0:
        k += 1
        if (d + timedelta(days=k)).weekday() < 5:
            n -= 1
    return d + timedelta(days=k)


# ------------------------------------------------------------- price tasks
def _price_dataset(symbol: str, horizon: int, target: str):
    h = ms.history(symbol)
    closes, dates = h["close"], h["dates"]
    rows = pf.price_feature_rows(closes)
    if len(rows) < 400:
        raise ApiError(f"{symbol} needs more history for this task ({len(rows)} usable rows; >= 400 required).", 409,
                       "insufficient_data")
    lab, X, y = [], [], []
    for r in rows:
        if target == "return":
            t = pf.forward_return(closes, r["index"], horizon)
        elif target == "volatility":
            t = pf.forward_volatility(closes, r["index"], horizon)
        else:
            fr = pf.forward_return(closes, r["index"], horizon)
            t = None if fr is None else (1 if fr > 0 else 0)
        if t is not None:
            lab.append(r)
            X.append(r["x"])
            y.append(t)
    return h, rows, lab, X, y


def _period(dates, idx_rows, rng):
    return dates[idx_rows[rng.start]["index"]].isoformat(), dates[idx_rows[rng.stop - 1]["index"]].isoformat()


def train_return_forecast(symbol, algorithm, horizon, user):
    h, rows, lab, X, y = _price_dataset(symbol, horizon, "return")
    try:
        sp = chronological_split(len(X), 0.25, 0.15, gap=horizon)
    except ValidationError as exc:
        raise ApiError(str(exc), 409, "insufficient_data")
    model = _new_model("regression", algorithm).fit(take(X, sp["train"]), take(y, sp["train"]))
    val_res = [a - b for a, b in zip(take(y, sp["validation"]), model.predict(take(X, sp["validation"])))]
    q10, q90 = quantile(val_res, 0.1), quantile(val_res, 0.9)
    yt, pt = take(y, sp["test"]), model.predict(take(X, sp["test"]))
    metrics = pm.regression_report(yt, pt)
    metrics["interval_coverage_80"] = round_or_none(sum(1 for a, p in zip(yt, pt) if p + q10 <= a <= p + q90) / len(yt), 4)
    train_mean = mean(take(y, sp["train"]))
    baseline = {"zero_return": pm.regression_report(yt, [0.0] * len(yt)),
                "historical_mean": pm.regression_report(yt, [train_mean] * len(yt))}
    wf = []
    for tr, te in walk_forward_splits(len(X), 4, 0.4, gap=horizon):
        m = _new_model("regression", algorithm).fit(take(X, tr), take(y, tr))
        p = m.predict(take(X, te))
        wf.append({"train_end": h["dates"][lab[tr.stop - 1]["index"]], "test": _period(h["dates"], lab, te),
                   **pm.regression_report(take(y, te), p)})
    imp = permutation_importance(model.predict, take(X, sp["test"]), yt,
                                 lambda a, b: -pm.rmse(a, b), pf.PRICE_FEATURES)
    last = rows[-1]
    pred = model.predict([last["x"]])[0]
    return model, {
        "subject": symbol, "target": f"{horizon}-day forward simple return", "horizon": horizon, "features": pf.PRICE_FEATURES,
        "split": sp, "lab": lab, "dates": h["dates"], "metrics": metrics, "baseline": baseline, "walk_forward": wf,
        "importance": imp, "extra": {"residual_q10": q10, "residual_q90": q90},
        "prediction": {"as_of": h["dates"][last["index"]], "value": pred, "lower": pred + q10, "upper": pred + q90},
        "provenance": {"source": h["source"], "as_of": h["as_of"], "observations": h["observations"]},
        "limitations": "Daily equity returns are close to unpredictable; compare against the zero-return baseline before "
                       "trusting any signal. Intervals are empirical 10-90% residual quantiles from the validation window.",
    }


def train_trend(symbol, algorithm, horizon, user):
    h, rows, lab, X, y = _price_dataset(symbol, horizon, "trend")
    try:
        sp = chronological_split(len(X), 0.25, 0.15, gap=horizon)
    except ValidationError as exc:
        raise ApiError(str(exc), 409, "insufficient_data")
    ytr = take(y, sp["train"])
    if len(set(ytr)) < 2:
        raise ApiError("Training labels contain a single class.", 409, "insufficient_data")
    model = _new_model("classification", algorithm, {"class_weight": None}).fit(take(X, sp["train"]), ytr)
    yt, prob = take(y, sp["test"]), model.predict_proba(take(X, sp["test"]))
    metrics = pm.classification_report(yt, prob, 0.5)
    metrics["curves"] = pm.curve_points(yt, prob)
    base_rate = mean(ytr)
    baseline = {"always_majority_class": {"accuracy": round_or_none(max(mean(yt), 1 - mean(yt)), 4)},
                "train_base_rate_prob": pm.classification_report(yt, [base_rate] * len(yt), 0.5)}
    wf = []
    for tr, te in walk_forward_splits(len(X), 4, 0.4, gap=horizon):
        ytr_f = take(y, tr)
        if len(set(ytr_f)) < 2:
            continue
        m = _new_model("classification", algorithm, {"class_weight": None}).fit(take(X, tr), ytr_f)
        p = m.predict_proba(take(X, te))
        r = pm.classification_report(take(y, te), p, 0.5)
        wf.append({"test": _period(h["dates"], lab, te), "accuracy": r["accuracy"], "roc_auc": r["roc_auc"], "f1": r["f1"]})
    imp = permutation_importance(model.predict_proba, take(X, sp["test"]), yt,
                                 lambda a, b: (pm.roc_auc(a, b) or 0.5), pf.PRICE_FEATURES)
    last = rows[-1]
    p_up = model.predict_proba([last["x"]])[0]
    return model, {
        "subject": symbol, "target": f"1 if the {horizon}-day forward return > 0", "horizon": horizon,
        "features": pf.PRICE_FEATURES, "split": sp, "lab": lab, "dates": h["dates"], "metrics": metrics, "baseline": baseline,
        "walk_forward": wf, "importance": imp, "extra": {},
        "prediction": {"as_of": h["dates"][last["index"]], "probability": p_up, "label": "up" if p_up >= 0.5 else "down"},
        "provenance": {"source": h["source"], "as_of": h["as_of"], "observations": h["observations"]},
        "limitations": "Overlapping forward windows make consecutive labels dependent; accuracy near the base rate means "
                       "no usable edge. Probability is the model's estimate, not a calibrated forecast.",
    }


def train_volatility(symbol, algorithm, horizon, user):
    horizon = max(2, horizon)
    h = ms.history(symbol)
    closes, dates = h["close"], h["dates"]
    if algorithm in ("har", "ewma"):
        rows = pf.har_features(closes)
    else:
        rows = pf.price_feature_rows(closes)
    lab, X, y = [], [], []
    for r in rows:
        t = pf.forward_volatility(closes, r["index"], horizon)
        if t is not None:
            lab.append(r)
            X.append(r["x"])
            y.append(t)
    if len(X) < 300:
        raise ApiError(f"{symbol} needs more history ({len(X)} usable rows).", 409, "insufficient_data")
    sp = chronological_split(len(X), 0.25, 0.15, gap=horizon)
    lr = [0.0] + log_returns(closes)
    ew = ewma_volatility(lr[1:], 0.94)
    ewma_at = {i + 1: ew[i] * math.sqrt(252) for i in range(len(ew))}
    if algorithm == "ewma":
        model = None
        predict = lambda xs, idx: [ewma_at[lab[k]["index"]] for k in idx]  # noqa: E731
        pt = predict(None, list(sp["test"]))
        vres = [a - b for a, b in zip(take(y, sp["validation"]), predict(None, list(sp["validation"])))]
    else:
        kind_alg = "ridge" if algorithm == "har" else algorithm
        model = _new_model("regression", kind_alg, {"alpha": 1e-6, "backend": "pure-python"} if algorithm == "har" else {})
        model.fit(take(X, sp["train"]), take(y, sp["train"]))
        pt = model.predict(take(X, sp["test"]))
        vres = [a - b for a, b in zip(take(y, sp["validation"]), model.predict(take(X, sp["validation"])))]
    yt = take(y, sp["test"])
    metrics = pm.regression_report(yt, pt)
    metrics["qlike"] = round_or_none(pm.qlike(yt, pt), 6)
    vol21 = {r["index"]: r for r in pf.price_feature_rows(closes)}
    rw = []
    for k in sp["test"]:
        i = lab[k]["index"]
        rw.append(vol21[i]["x"][3] if i in vol21 else ewma_at[i])
    baseline = {"random_walk_21d_vol": {**pm.regression_report(yt, rw), "qlike": round_or_none(pm.qlike(yt, rw), 6)}}
    if algorithm != "ewma":
        baseline["ewma_0.94"] = {**pm.regression_report(yt, [ewma_at[lab[k]["index"]] for k in sp["test"]]),
                                 "qlike": round_or_none(pm.qlike(yt, [ewma_at[lab[k]["index"]] for k in sp["test"]]), 6)}
    q10, q90 = quantile(vres, 0.1), quantile(vres, 0.9)
    names = ["rv_daily", "rv_weekly", "rv_monthly"] if algorithm in ("har", "ewma") else pf.PRICE_FEATURES
    imp = permutation_importance(model.predict, take(X, sp["test"]), yt, lambda a, b: -pm.rmse(a, b), names) if model else []
    last = rows[-1]
    pred = ewma_at[last["index"]] if algorithm == "ewma" else model.predict([last["x"]])[0]
    wf = []
    if model is not None:
        for tr, te in walk_forward_splits(len(X), 4, 0.4, gap=horizon):
            m = _new_model("regression", "ridge" if algorithm == "har" else algorithm,
                           {"alpha": 1e-6, "backend": "pure-python"} if algorithm == "har" else {}).fit(take(X, tr), take(y, tr))
            wf.append({"test": _period(dates, lab, te), **pm.regression_report(take(y, te), m.predict(take(X, te)))})
    coef = None
    if algorithm == "har" and isinstance(model, PureRidge):
        coef = dict(zip(names, model.coef))
    return model, {
        "subject": symbol, "target": f"annualised realised volatility over the next {horizon} trading days",
        "horizon": horizon, "features": names, "split": sp, "lab": lab, "dates": dates, "metrics": metrics,
        "baseline": baseline, "walk_forward": wf, "importance": imp,
        "extra": {"residual_q10": q10, "residual_q90": q90, "standardised_coefficients": coef},
        "prediction": {"as_of": dates[last["index"]], "value": pred, "lower": max(0.0, pred + q10), "upper": pred + q90},
        "provenance": {"source": h["source"], "as_of": h["as_of"], "observations": h["observations"]},
        "limitations": "Volatility is persistent and therefore more forecastable than returns, but regime shifts "
                       "(crises) produce large errors. QLIKE is the preferred loss for variance forecasts.",
    }


def train_regime(symbol, user):
    h = ms.history(symbol)
    rows = pf.regime_rows(h["close"])
    if len(rows) < 250:
        raise ApiError("Not enough history for regime detection.", 409, "insufficient_data")
    X = [r["x"] for r in rows]
    sc = Scaler().fit(X)
    Xs = sc.transform(X)
    km = PureKMeans(k=3, n_init=4, seed=7).fit(Xs) if not sklearn_status()["available"] else None
    if km is None:
        m = make_model("clustering", "kmeans", {"k": 3})
        m.fit(Xs)
        labels = [int(v) for v in m.est.labels_]
        backend, inertia = "scikit-learn", float(m.est.inertia_)
    else:
        labels, backend, inertia = km.labels, "pure-python", km.inertia
    stats = {}
    for c in range(3):
        mem = [X[i] for i in range(len(X)) if labels[i] == c]
        stats[c] = {"days": len(mem), "avg_annualised_return": mean([m[0] for m in mem]) if mem else None,
                    "avg_volatility": mean([m[1] for m in mem]) if mem else None}
    order = sorted(stats, key=lambda c: stats[c]["avg_volatility"] or 0)
    names = {order[0]: "Calm", order[1]: "Normal", order[2]: "Stressed / high volatility"}
    timeline = [{"date": h["dates"][r["index"]], "regime": names[labels[i]]} for i, r in enumerate(rows)]
    trans = {a: {b: 0 for b in names.values()} for a in names.values()}
    for a, b in zip(timeline[:-1], timeline[1:]):
        trans[a["regime"]][b["regime"]] += 1
    step = max(1, len(timeline) // 1500)
    return None, {
        "subject": symbol, "target": "unsupervised regime label (k-means on rolling 21-day return and volatility)",
        "horizon": None, "features": ["annualised_21d_return", "annualised_21d_volatility"], "split": None, "lab": rows,
        "dates": h["dates"], "metrics": {"inertia": round(inertia, 3), "observations": len(rows)},
        "baseline": {}, "walk_forward": [], "importance": [], "backend": backend,
        "extra": {"regimes": [{"regime": names[c], **{k: round_or_none(v, 4) if isinstance(v, float) else v
                                                      for k, v in stats[c].items()}} for c in order],
                  "timeline": timeline[::step], "transitions": trans, "current_regime": timeline[-1]},
        "prediction": {"as_of": timeline[-1]["date"], "label": timeline[-1]["regime"]},
        "provenance": {"source": h["source"], "as_of": h["as_of"], "observations": h["observations"]},
        "limitations": "Clusters are descriptive and fitted on the full history (in-sample); labels are assigned by "
                       "volatility rank. Use as context, not as a trading signal.",
    }


def train_asset_risk(user):
    syms = ms.symbols_with_data(investable_only=False, min_obs=260)
    bench = get_setting("benchmark_symbol", "VTI")
    b_hist = ms.history(bench) if bench in syms else None
    rows = []
    for s in syms:
        h = ms.history(s, date.today() - timedelta(days=400))
        c = h["close"][-253:]
        if len(c) < 200:
            continue
        r = [c[i] / c[i - 1] - 1 for i in range(1, len(c))]
        vol = stdev(r) * math.sqrt(252)
        mdd = max_drawdown(c)["max_drawdown"]
        dd = math.sqrt(mean([min(0, x) ** 2 for x in r])) * math.sqrt(252)
        bt = None
        if b_hist:
            bmap = dict(zip(b_hist["dates"], b_hist["close"]))
            pairs = [(h["dates"][-len(c):][i], c[i]) for i in range(len(c))]
            common = [(d, px, bmap[d]) for d, px in pairs if d in bmap]
            if len(common) > 60:
                ar = [common[i][1] / common[i - 1][1] - 1 for i in range(1, len(common))]
                br = [common[i][2] / common[i - 1][2] - 1 for i in range(1, len(common))]
                bt = calc_beta(ar, br)
        rows.append({"symbol": s, "volatility_1y": vol, "max_drawdown_1y": mdd, "downside_deviation": dd, "beta": bt,
                     "as_of": h["as_of"]})
    if len(rows) < 3:
        raise ApiError("At least three assets with one year of history are required.", 409, "insufficient_data")
    X = [[r["volatility_1y"], abs(r["max_drawdown_1y"]), r["downside_deviation"]] for r in rows]
    Xs = Scaler().fit(X).transform(X)
    if len(rows) >= 6:
        km = PureKMeans(k=3, n_init=6, seed=3).fit(Xs)
        labels = km.labels
        method = "k-means (k=3) on standardised volatility, drawdown and downside deviation"
    else:
        order = sorted(range(len(rows)), key=lambda i: rows[i]["volatility_1y"])
        labels = [0] * len(rows)
        for rank, i in enumerate(order):
            labels[i] = min(2, rank * 3 // len(rows))
        method = "volatility terciles (fewer than 6 assets)"
    avg = {c: mean([rows[i]["volatility_1y"] for i in range(len(rows)) if labels[i] == c] or [0]) for c in set(labels)}
    rank = {c: n for n, c in enumerate(sorted(avg, key=lambda c: avg[c]))}
    names = ["Low risk", "Medium risk", "High risk"]
    for i, r in enumerate(rows):
        r["risk_class"] = names[min(2, rank[labels[i]] if len(avg) == 3 else round(rank[labels[i]] * 2 / max(1, len(avg) - 1)))]
        for k in ("volatility_1y", "max_drawdown_1y", "downside_deviation", "beta"):
            r[k] = round_or_none(r[k], 4)
    return None, {"subject": "universe", "target": "risk class", "horizon": None,
                  "features": ["volatility_1y", "max_drawdown_1y", "downside_deviation"], "split": None, "lab": [],
                  "dates": [], "metrics": {"assets": len(rows)}, "baseline": {}, "walk_forward": [], "importance": [],
                  "backend": "pure-python", "extra": {"assets": sorted(rows, key=lambda r: r["volatility_1y"] or 0),
                                                      "method": method},
                  "prediction": None, "provenance": {"symbols": syms},
                  "limitations": "Trailing one-year statistics; classes are relative to the current universe."}


# ------------------------------------------------------------- transaction tasks
def _dataset_rows(dataset: str, cap: int):
    """Load model-ready features for a dataset in time order. Returns (ids, timestamps, X, y, names, schema)."""
    total = db.session.scalar(select(func.count(Transaction.id)).where(Transaction.dataset_key == dataset))
    if not total:
        raise ApiError(f"No transactions loaded for dataset '{dataset}'.", 409, "no_data")
    ids, ts, X, y = [], [], [], []
    if dataset == "ulb_creditcard":
        names = [f"V{i}" for i in range(1, 29)] + ["log_amount", "hour_relative"]
        q = (select(Transaction.id, Transaction.timestamp, Transaction.amount, Transaction.features, Transaction.label)
             .where(Transaction.dataset_key == dataset).order_by(Transaction.timestamp, Transaction.id).limit(cap))
        for r in db.session.execute(q.execution_options(yield_per=10_000)):
            secs = (r.timestamp - datetime_min()).total_seconds()
            X.append(list(r.features) + [math.log1p(r.amount), (secs / 3600.0) % 24])
            y.append(int(r.label or 0))
            ids.append(r.id)
            ts.append(r.timestamp)
        return ids, ts, X, y, names, "ulb_pca_v1"
    home = {a: c for a, c in db.session.execute(select(Account.id, Customer.country).join(Customer, Account.customer_id == Customer.id))}
    eng = BehaviouralFraudEngine(get_setting("fraud_config", {}))
    q = (select(Transaction.id, Transaction.timestamp, Transaction.amount, Transaction.from_account_id,
                Transaction.to_account_id, Transaction.channel, Transaction.merchant_category, Transaction.counterparty_name,
                Transaction.counterparty_country, Transaction.origin_country, Transaction.label, Transaction.label_kind)
         .where(Transaction.dataset_key == dataset).order_by(Transaction.timestamp, Transaction.id).limit(cap))
    for r in db.session.execute(q.execution_options(yield_per=10_000)):
        tx = r._asdict()
        tx["home_country"] = home.get(r.from_account_id)
        feats, _ = eng.process(tx)
        if r.from_account_id is None:  # inbound-only / cash deposits carry no spending behaviour to score
            continue
        X.append(feats)
        y.append(1 if (r.label and r.label_kind == "fraud") else 0)
        ids.append(r.id)
        ts.append(r.timestamp)
    return ids, ts, X, y, list(BEHAVIOURAL_FEATURES), "behavioural_v1"


def datetime_min():
    from ..integrations.datasets.public_datasets import ULB_TIME_ANCHOR

    return ULB_TIME_ANCHOR


def _np(x):
    if sklearn_status()["available"]:
        import numpy as np

        return np.asarray(x, dtype="float32")
    return x


def train_fraud(dataset, algorithm, user):
    cap = current_app.config["ML_MAX_TRAIN_ROWS"]
    ids, ts, X, y, names, schema = _dataset_rows(dataset, cap)
    n = len(X)
    if n < 500 or sum(y) < 10:
        raise ApiError(f"Dataset '{dataset}' has too few rows ({n}) or fraud labels ({sum(y)}) for supervised training.",
                       409, "insufficient_data")
    a, b = int(n * 0.60), int(n * 0.75)
    tr, va, te = range(0, a), range(a, b), range(b, n)
    seg_pos = [sum(y[i] for i in seg) for seg in (tr, va, te)]
    if min(seg_pos) < 3:
        raise ApiError(f"Too few fraud labels per chronological segment (train/validation/test = {seg_pos}); "
                       "a reliable time-ordered evaluation is not possible on this dataset.", 409, "insufficient_labels")
    Xtr, ytr = [X[i] for i in tr], [y[i] for i in tr]
    note = ""
    if not sklearn_status()["available"] and len(Xtr) > 40_000:
        rng = random.Random(0)  # pure-Python fallback: keep all frauds + a sample of legitimate rows
        keep = [i for i in range(len(Xtr)) if ytr[i]] + rng.sample([i for i in range(len(Xtr)) if not ytr[i]], 30_000)
        keep.sort()
        Xtr, ytr = [Xtr[i] for i in keep], [ytr[i] for i in keep]
        note = "Pure-Python fallback trained on all frauds + 30,000 sampled legitimate training rows. "
    model = _new_model("classification", algorithm, {"class_weight": "balanced"})
    t0 = time.perf_counter()
    model.fit(_np(Xtr), ytr)
    fit_s = time.perf_counter() - t0
    pv = model.predict_proba(_np([X[i] for i in va]))
    yv = [y[i] for i in va]
    thr = pm.best_f1_threshold(yv, pv) if sum(yv) else 0.5
    pt = model.predict_proba(_np([X[i] for i in te]))
    yt = [y[i] for i in te]
    metrics = pm.classification_report(yt, pt, thr)
    k = max(50, len(yt) // 1000)
    metrics["precision_at_k"] = {"k": k, "value": round_or_none(pm.precision_at_k(yt, pt, k), 4)}
    metrics["curves"] = pm.curve_points(yt, pt)
    metrics["threshold_selection"] = "maximum F1 on the validation window (never on test data)"
    imp_native = model.importances()
    if imp_native:
        imp = sorted([{"feature": f, "importance": round(v, 6)} for f, v in zip(names, imp_native)], key=lambda d: -d["importance"])
    else:
        idx = list(range(len(yt)))
        sample = sorted(random.Random(1).sample(idx, min(3000, len(idx))))
        imp = permutation_importance(lambda xs: model.predict_proba(_np(xs)), [X[te.start + i] for i in sample],
                                     [yt[i] for i in sample], lambda a_, b_: pm.average_precision(a_, b_) or 0.0, names, 2)
    prior = sum(ytr) / len(ytr)
    baseline = {"constant_prior": {"pr_auc": round_or_none(sum(yt) / len(yt), 5), "roc_auc": 0.5,
                                   "note": "A no-skill model's PR-AUC equals the positive rate."}, "train_prior": round(prior, 5)}
    return model, {
        "subject": dataset, "target": "fraud label (1 = fraud)", "horizon": None, "features": names,
        "split": {"train": tr, "validation": va, "test": te}, "lab": None, "dates": None,
        "periods": {"train": [ts[0], ts[a - 1]], "validation": [ts[a], ts[b - 1]], "test": [ts[b], ts[-1]]},
        "metrics": metrics, "baseline": baseline, "walk_forward": [], "importance": imp,
        "extra": {"threshold": thr, "feature_schema": schema, "dataset": dataset, "fit_seconds": round(fit_s, 2),
                  "rows": n, "positives": sum(y)},
        "prediction": None, "provenance": {"dataset": dataset, "rows": n, "positives": sum(y)},
        "limitations": note + ("Labels come from the public ULB research dataset (anonymised PCA features)."
                               if dataset == "ulb_creditcard" else
                               "Labels are SYNTHETIC injected typologies; performance on real data will differ.") +
                       " Scores rank transactions for human review; they are not proof of fraud.",
    }


def train_anomaly(dataset, algorithm, user):
    cap = current_app.config["ML_MAX_TRAIN_ROWS"]
    ids, ts, X, y, names, schema = _dataset_rows(dataset, cap)
    n = len(X)
    if n < 500:
        raise ApiError("Not enough transactions for anomaly detection.", 409, "insufficient_data")
    cut = int(n * 0.75)
    model = _new_model("anomaly", algorithm)
    model.fit(_np(X[:cut]))
    scores = model.score(_np(X[cut:]))
    yt = y[cut:]
    metrics = {"n_scored": len(scores), "score_p99": round_or_none(quantile(scores, 0.99), 5)}
    if sum(yt):
        metrics.update({"roc_auc_vs_labels": round_or_none(pm.roc_auc(yt, scores), 4),
                        "pr_auc_vs_labels": round_or_none(pm.average_precision(yt, scores), 4),
                        "base_rate": round_or_none(sum(yt) / len(yt), 5),
                        "precision_top_1pct": round_or_none(pm.precision_at_k(yt, scores, max(1, len(yt) // 100)), 4)})
    return model, {"subject": dataset, "target": "unsupervised anomaly score (labels used only for evaluation)",
                   "horizon": None, "features": names, "split": {"train": range(0, cut), "test": range(cut, n)},
                   "lab": None, "dates": None, "periods": {"train": [ts[0], ts[cut - 1]], "test": [ts[cut], ts[-1]]},
                   "metrics": metrics, "baseline": {"random_scores": {"roc_auc": 0.5}}, "walk_forward": [],
                   "importance": [], "extra": {"feature_schema": schema, "dataset": dataset}, "prediction": None,
                   "provenance": {"dataset": dataset, "rows": n},
                   "limitations": "Unsupervised: high scores mean 'unusual', not 'fraudulent'."}


def train_credit(algorithm, user, lgd: float = 0.45, ccf: float = 1.0):
    if not 0.0 < lgd <= 1.0 or not 0.0 < ccf <= 1.5:
        raise ApiError("LGD must be in (0, 1] and CCF in (0, 1.5].", 422, "validation_error")
    exps = db.session.execute(select(CreditExposure).order_by(CreditExposure.id)).scalars().all()
    if len(exps) < 200:
        raise ApiError("Load the German Credit dataset first (Data Sources).", 409, "no_data")
    rows = [e.attributes for e in exps]
    y = [int(e.default_flag or 0) for e in exps]
    enc = cr.build_encoder(rows)
    X = cr.encode(rows, enc)
    rng = random.Random(2024)  # cross-sectional data: stratified random split with a fixed seed
    pos = [i for i in range(len(y)) if y[i]]
    neg = [i for i in range(len(y)) if not y[i]]
    rng.shuffle(pos)
    rng.shuffle(neg)
    te = sorted(pos[: int(len(pos) * 0.3)] + neg[: int(len(neg) * 0.3)])
    tr = sorted(set(range(len(y))) - set(te))
    model = _new_model("classification", algorithm, {"class_weight": None})
    model.fit(_np([X[i] for i in tr]), [y[i] for i in tr])
    pt = model.predict_proba(_np([X[i] for i in te]))
    yt = [y[i] for i in te]
    metrics = pm.classification_report(yt, pt, 0.5)
    auc = metrics["roc_auc"] or 0.5
    metrics.update({"gini": round_or_none(2 * auc - 1, 4), "ks": round_or_none(cr.ks_statistic(yt, pt), 4),
                    "calibration": cr.calibration_table(yt, pt, 5), "curves": pm.curve_points(yt, pt)})
    # expected cost using the dataset's documented cost matrix (bad classified good = 5, good classified bad = 1)
    best = min(((t / 100.0, sum(5 for a, p in zip(yt, pt) if a == 1 and p < t / 100.0) +
                 sum(1 for a, p in zip(yt, pt) if a == 0 and p >= t / 100.0)) for t in range(5, 96, 5)), key=lambda z: z[1])
    metrics["cost_optimal_threshold"] = {"threshold": best[0], "total_cost": best[1],
                                         "cost_matrix": "bad->good = 5, good->bad = 1 (UCI documentation)"}
    imp_native = model.importances()
    imp = sorted([{"feature": f, "importance": round(v, 6)} for f, v in zip(enc["feature_names"], imp_native or [])],
                 key=lambda d: -d["importance"])[:25]
    coef = None
    if hasattr(model, "coef") and isinstance(model, PureLogistic):
        coef = sorted([{"feature": f, "coefficient": round(c, 4)} for f, c in zip(enc["feature_names"], model.coef)],
                      key=lambda d: -abs(d["coefficient"]))[:20]
    pd_all = model.predict_proba(_np(X))
    now = utcnow()
    for e, p in zip(exps, pd_all):
        e.pd, e.lgd = float(p), lgd
        e.ead = e.exposure_amount * ccf
        e.ecl = cr.expected_credit_loss(e.pd, lgd, e.ead)
        e.risk_grade = cr.grade_for(e.pd)
        e.scored_at = now
    return model, {
        "subject": "uci_german_credit", "target": "default flag (1 = bad credit risk)", "horizon": None,
        "features": enc["feature_names"], "split": {"train": tr, "test": te}, "lab": None, "dates": None,
        "metrics": metrics, "baseline": {"constant_base_rate": {"roc_auc": 0.5, "base_rate": round(sum(y) / len(y), 4)}},
        "walk_forward": [], "importance": imp,
        "extra": {"lgd": lgd, "ccf": ccf, "excluded_features": cr.EXCLUDED_FROM_MODEL, "coefficients": coef,
                  "encoder": {"levels": enc["levels"], "stats": enc["stats"]}, "scored_exposures": len(exps)},
        "prediction": None, "provenance": {"dataset": "UCI Statlog German Credit (CC BY 4.0)", "rows": len(y)},
        "limitations": "Cross-sectional data without dates, so a stratified random split (seed 2024) is used. PD is the "
                       "probability of a 'bad' outcome over the loan life, not a calibrated 12-month PD. Exposures are "
                       "scored in-sample for the illustration. Protected attributes are excluded from features.",
    }


# ------------------------------------------------------------- orchestration
def train(user, payload: dict) -> dict:
    task = payload.get("task")
    if task not in TASKS:
        raise ApiError(f"task must be one of {', '.join(TASKS)}.", 422, "validation_error")
    spec = TASKS[task]
    algorithm = payload.get("algorithm") or spec["algorithms"][0]
    if algorithm not in spec["algorithms"]:
        raise ApiError(f"algorithm must be one of {', '.join(spec['algorithms'])} for {task}.", 422, "validation_error")
    horizon = int(payload.get("horizon") or (5 if task == "return_forecast" else 10 if task == "volatility_forecast" else 21))
    if not 1 <= horizon <= 126:
        raise ApiError("horizon must be between 1 and 126 trading days.", 422, "validation_error")
    t0 = time.perf_counter()
    if spec["subject"] == "symbol":
        symbol = ms.get_asset(str(payload.get("symbol") or "")).symbol
        if task == "return_forecast":
            model, res = train_return_forecast(symbol, algorithm, horizon, user)
        elif task == "trend_classification":
            model, res = train_trend(symbol, algorithm, horizon, user)
        elif task == "volatility_forecast":
            model, res = train_volatility(symbol, algorithm, horizon, user)
        else:
            model, res = train_regime(symbol, user)
    elif task == "asset_risk_clustering":
        model, res = train_asset_risk(user)
    elif task == "credit_pd":
        model, res = train_credit(algorithm, user, float(payload.get("lgd", 0.45)), float(payload.get("ccf", 1.0)))
    else:
        dataset = payload.get("dataset") or ("ulb_creditcard" if db.session.scalar(select(func.count(Transaction.id)).where(
            Transaction.dataset_key == "ulb_creditcard")) else "synthetic_aml")
        model, res = (train_fraud if task == "fraud_classification" else train_anomaly)(dataset, algorithm, user)
    seconds = time.perf_counter() - t0
    name = f"{task}:{res['subject']}:{algorithm}"
    mv = ModelVersion(name=name, version=_next_version(name), task=task, algorithm=algorithm,
                      backend=res.get("backend") or (getattr(model, "backend", "pure-python") if model else "pure-python"),
                      subject=res["subject"], target=res["target"], horizon_days=res["horizon"], features=res["features"],
                      params={k: v for k, v in payload.items() if k in ("horizon", "lgd", "ccf", "dataset")},
                      metrics=res["metrics"], baseline_metrics=res["baseline"], walk_forward=res["walk_forward"],
                      feature_importance=res["importance"], extra=_jsonable(res["extra"]), status="active",
                      data_provenance=_jsonable(res["provenance"]), library_versions=_lib_versions(),
                      limitations=res["limitations"], created_by=user.id, training_seconds=round(seconds, 2))
    sp = res.get("split")
    if sp and res.get("lab") and res.get("dates"):
        lab, dates = res["lab"], res["dates"]
        mv.train_start, mv.train_end = str(dates[lab[sp["train"].start]["index"]]), str(dates[lab[sp["train"].stop - 1]["index"]])
        mv.test_start, mv.test_end = str(dates[lab[sp["test"].start]["index"]]), str(dates[lab[sp["test"].stop - 1]["index"]])
    elif res.get("periods"):
        p = res["periods"]
        mv.train_start, mv.train_end = str(p["train"][0]), str(p["train"][1])
        mv.test_start, mv.test_end = str(p["test"][0]), str(p["test"][1])
    if sp:
        mv.n_train, mv.n_test = len(sp["train"]), len(sp["test"])
    for old in db.session.execute(select(ModelVersion).where(ModelVersion.name == name, ModelVersion.status == "active")).scalars():
        old.status = "archived"
    db.session.add(mv)
    db.session.flush()
    if model is not None:
        _save_artifact(mv, model)
    pred = res.get("prediction")
    if pred:
        h = res["horizon"]
        db.session.add(Prediction(model_version_id=mv.id, subject=res["subject"], as_of=pred["as_of"], horizon_days=h,
                                  target_date=_business_days_after(pred["as_of"], h) if h else None,
                                  predicted_value=pred.get("value"), predicted_label=pred.get("label"),
                                  probability=pred.get("probability"), lower=pred.get("lower"), upper=pred.get("upper")))
    audit("ml.train", "model_version", mv.id, {"name": name, "version": mv.version, "seconds": round(seconds, 1)})
    db.session.commit()
    return model_dict(mv, full=True)


def _jsonable(obj):
    return json.loads(json.dumps(obj, default=lambda o: o.isoformat() if hasattr(o, "isoformat") else str(o)))


def model_dict(mv: ModelVersion, full: bool = False) -> dict:
    m = mv.metrics or {}
    headline = {k: m.get(k) for k in ("rmse", "mae", "directional_accuracy", "qlike", "accuracy", "roc_auc", "pr_auc", "f1",
                                      "gini", "ks", "inertia", "roc_auc_vs_labels") if m.get(k) is not None}
    d = {"id": mv.id, "name": mv.name, "version": mv.version, "task": mv.task, "task_label": TASKS.get(mv.task, {}).get("label"),
         "algorithm": mv.algorithm, "backend": mv.backend, "subject": mv.subject, "target": mv.target,
         "horizon_days": mv.horizon_days, "status": mv.status, "headline_metrics": headline, "created_at": mv.created_at,
         "train_period": [mv.train_start, mv.train_end], "test_period": [mv.test_start, mv.test_end],
         "n_train": mv.n_train, "n_test": mv.n_test, "training_seconds": mv.training_seconds}
    if full:
        extra = dict(mv.extra or {})
        extra.pop("state", None)
        extra.pop("encoder", None)
        d.update({"features": mv.features, "params": mv.params, "metrics": mv.metrics, "baseline_metrics": mv.baseline_metrics,
                  "walk_forward": mv.walk_forward, "feature_importance": mv.feature_importance, "extra": extra,
                  "data_provenance": mv.data_provenance, "library_versions": mv.library_versions,
                  "limitations": mv.limitations,
                  "predictions": [prediction_dict(p) for p in db.session.execute(select(Prediction).where(
                      Prediction.model_version_id == mv.id).order_by(Prediction.id.desc()).limit(50)).scalars()]})
    return d


def prediction_dict(p: Prediction) -> dict:
    return {"id": p.id, "model_version_id": p.model_version_id, "model": p.model.name if p.model else None,
            "subject": p.subject, "as_of": p.as_of, "horizon_days": p.horizon_days, "target_date": p.target_date,
            "predicted_value": round_or_none(p.predicted_value, 6), "predicted_label": p.predicted_label,
            "probability": round_or_none(p.probability, 4), "lower": round_or_none(p.lower, 6),
            "upper": round_or_none(p.upper, 6), "realized_value": round_or_none(p.realized_value, 6),
            "realized_label": p.realized_label, "created_at": p.created_at}


def list_models(task: str | None = None, status: str | None = None) -> list[dict]:
    q = select(ModelVersion).order_by(ModelVersion.id.desc())
    if task:
        q = q.where(ModelVersion.task == task)
    if status:
        q = q.where(ModelVersion.status == status)
    return [model_dict(m) for m in db.session.execute(q.limit(200)).scalars()]


def get_model(mid: int) -> dict:
    return model_dict(get_or_404(ModelVersion, mid, "Model"), full=True)


def set_status(mid: int, status: str) -> dict:
    if status not in ("active", "archived"):
        raise ApiError("status must be 'active' or 'archived'.", 422, "validation_error")
    mv = get_or_404(ModelVersion, mid, "Model")
    if status == "active":
        for other in db.session.execute(select(ModelVersion).where(ModelVersion.name == mv.name, ModelVersion.id != mid)).scalars():
            other.status = "archived"
    mv.status = status
    audit("ml.status", "model_version", mid, {"status": status})
    db.session.commit()
    return model_dict(mv)


def predict_latest(mid: int) -> dict:
    """Re-run a stored price model on the newest data (no retraining) and store the prediction."""
    mv = get_or_404(ModelVersion, mid, "Model")
    if mv.task not in ("return_forecast", "trend_classification", "volatility_forecast") or mv.algorithm == "ewma":
        raise ApiError("On-demand prediction is available for return, trend and volatility models (not EWMA).", 409,
                       "unsupported")
    h = ms.history(mv.subject)
    rows = pf.har_features(h["close"]) if mv.algorithm == "har" else pf.price_feature_rows(h["close"])
    if not rows:
        raise ApiError("Not enough data to build features.", 409, "insufficient_data")
    model = load_predictor(mv)
    last = rows[-1]
    as_of = h["dates"][last["index"]]
    q10, q90 = (mv.extra or {}).get("residual_q10"), (mv.extra or {}).get("residual_q90")
    p = Prediction(model_version_id=mv.id, subject=mv.subject, as_of=as_of, horizon_days=mv.horizon_days,
                   target_date=_business_days_after(as_of, mv.horizon_days or 1))
    if mv.task == "trend_classification":
        prob = model.predict_proba(_np([last["x"]]))[0]
        p.probability, p.predicted_label = prob, "up" if prob >= 0.5 else "down"
    else:
        v = model.predict(_np([last["x"]]))[0]
        p.predicted_value = v
        if q10 is not None:
            p.lower, p.upper = v + q10, v + q90
    db.session.add(p)
    audit("ml.predict", "model_version", mid, {"as_of": str(as_of)})
    db.session.commit()
    return {**prediction_dict(p), "data_source": h["source"], "data_as_of": h["as_of"],
            "training_period": [mv.train_start, mv.train_end], "model_metrics": model_dict(mv)["headline_metrics"]}


def refresh_monitoring() -> dict:
    """Fill realised outcomes for matured predictions and report live accuracy per model."""
    pending = db.session.execute(select(Prediction).where(Prediction.realized_at.is_(None),
                                                          Prediction.target_date.is_not(None))).scalars().all()
    updated = 0
    cache = {}
    for p in pending:
        mv = p.model
        if mv is None or mv.task not in ("return_forecast", "trend_classification", "volatility_forecast"):
            continue
        if p.subject not in cache:
            try:
                hh = ms.history(p.subject)
                cache[p.subject] = (hh["dates"], hh["close"])
            except ApiError:
                continue
        dates, closes = cache[p.subject]
        if p.as_of not in dates:
            continue
        i = dates.index(p.as_of)
        hzn = p.horizon_days or 1
        if i + hzn >= len(dates):
            continue
        if mv.task == "volatility_forecast":
            p.realized_value = pf.forward_volatility(closes, i, max(2, hzn))
        else:
            fr = closes[i + hzn] / closes[i] - 1
            p.realized_value = fr
            p.realized_label = "up" if fr > 0 else "down"
        p.realized_at = utcnow()
        updated += 1
    db.session.commit()
    summary = []
    for mv in db.session.execute(select(ModelVersion).where(ModelVersion.status == "active")).scalars():
        done = db.session.execute(select(Prediction).where(Prediction.model_version_id == mv.id,
                                                           Prediction.realized_at.is_not(None))).scalars().all()
        open_n = db.session.scalar(select(func.count(Prediction.id)).where(Prediction.model_version_id == mv.id,
                                                                           Prediction.realized_at.is_(None)))
        row = {"model_id": mv.id, "name": mv.name, "version": mv.version, "realized": len(done), "pending": open_n}
        if done and mv.task == "trend_classification":
            row["live_hit_rate"] = round(sum(1 for p in done if p.predicted_label == p.realized_label) / len(done), 4)
        elif done:
            row["live_mae"] = round_or_none(mean([abs(p.predicted_value - p.realized_value) for p in done
                                                  if p.predicted_value is not None and p.realized_value is not None] or [0]), 6)
        summary.append(row)
    return {"updated": updated, "models": summary}


def drift(mid: int) -> dict:
    """Population Stability Index of each feature: training window vs. the most recent 63 observations."""
    mv = get_or_404(ModelVersion, mid, "Model")
    if mv.task not in ("return_forecast", "trend_classification", "volatility_forecast") or not mv.train_start:
        raise ApiError("Drift monitoring is available for price-based models.", 409, "unsupported")
    h = ms.history(mv.subject)
    rows = pf.har_features(h["close"]) if mv.algorithm in ("har", "ewma") else pf.price_feature_rows(h["close"])
    t0, t1 = date.fromisoformat(mv.train_start), date.fromisoformat(mv.train_end)
    ref = [r["x"] for r in rows if t0 <= h["dates"][r["index"]] <= t1]
    recent = [r["x"] for r in rows[-63:]]
    out = []
    for j, name in enumerate(mv.features or []):
        v = pm.psi([r[j] for r in ref], [r[j] for r in recent])
        out.append({"feature": name, "psi": round_or_none(v, 4),
                    "status": None if v is None else ("significant shift" if v > 0.25 else "moderate shift" if v > 0.1 else "stable")})
    return {"model_id": mid, "reference_period": [mv.train_start, mv.train_end],
            "recent_period": [h["dates"][rows[-63]["index"]], h["dates"][rows[-1]["index"]]] if len(rows) >= 63 else None,
            "features": out, "rule_of_thumb": "PSI < 0.10 stable, 0.10-0.25 moderate shift, > 0.25 significant shift"}


def list_predictions(subject: str | None = None, limit: int = 100) -> list[dict]:
    q = select(Prediction).order_by(Prediction.id.desc()).limit(limit)
    if subject:
        q = q.where(Prediction.subject == subject.upper())
    return [prediction_dict(p) for p in db.session.execute(q).scalars()]


def active_model_for(task: str, subject: str | None = None) -> ModelVersion | None:
    q = select(ModelVersion).where(ModelVersion.task == task, ModelVersion.status == "active")
    if subject:
        q = q.where(ModelVersion.subject == subject)
    return db.session.execute(q.order_by(ModelVersion.id.desc())).scalars().first()
