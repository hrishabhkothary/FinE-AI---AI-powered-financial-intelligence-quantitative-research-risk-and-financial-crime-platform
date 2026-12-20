"""Unit tests: evaluation metrics, pure-Python models, validation splits, fraud, AML and screening engines."""
import random
from datetime import datetime, timedelta

import pytest

from app.engines.aml.rules import Tx, run_rules
from app.engines.aml.scoring import category_for, score_entity
from app.engines.fraud.detector import BehaviouralFraudEngine, combine_score, merged_config, priority_for
from app.engines.prediction import metrics as pm
from app.engines.prediction.models import PureKMeans, PureLogistic, PureRidge, RobustZAnomaly, make_model
from app.engines.prediction.validation import chronological_split, permutation_importance, walk_forward_splits
from app.engines.screening.matching import WatchlistIndex, jaro_winkler, normalize, similarity


def labelled(n=400, seed=2):
    rng = random.Random(seed)
    x = [[rng.gauss(0, 1), rng.gauss(0, 1), rng.gauss(0, 1)] for _ in range(n)]
    y = [1 if r[0] * 1.5 - r[1] + rng.gauss(0, 0.7) > 0.8 else 0 for r in x]
    return x, y


# ------------------------------------------------------------------ metrics
def test_auc_and_average_precision_match_sklearn():
    sk = pytest.importorskip("sklearn.metrics")
    rng = random.Random(1)
    y = [1 if rng.random() < 0.2 else 0 for _ in range(500)]
    s = [rng.random() + 0.4 * v for v in y]
    assert pm.roc_auc(y, s) == pytest.approx(sk.roc_auc_score(y, s))
    assert pm.average_precision(y, s) == pytest.approx(sk.average_precision_score(y, s))


def test_classification_report_and_threshold_selection():
    y = [1, 1, 0, 0, 1, 0]
    p = [0.9, 0.6, 0.4, 0.2, 0.3, 0.7]
    r = pm.classification_report(y, p, 0.5)
    assert r["confusion"] == {"tp": 2, "fp": 1, "fn": 1, "tn": 2}
    assert r["precision"] == pytest.approx(2 / 3, abs=1e-4) and r["recall"] == pytest.approx(2 / 3, abs=1e-4)
    assert pm.best_f1_threshold([1, 0, 1, 0], [0.9, 0.8, 0.7, 0.1]) in (0.7, 0.9)
    assert pm.precision_at_k([1, 0, 1], [0.9, 0.8, 0.1], 2) == 0.5


def test_regression_metrics_and_qlike():
    r = pm.regression_report([1.0, 2.0, 3.0], [1.0, 2.0, 4.0])
    assert r["mae"] == pytest.approx(1 / 3) and r["rmse"] == pytest.approx((1 / 3) ** 0.5)
    assert pm.qlike([0.2, 0.3], [0.2, 0.3]) == pytest.approx(0.0)
    assert pm.psi(list(range(100)), list(range(100))) == pytest.approx(0.0, abs=1e-9)


# ------------------------------------------------------------------ models
def test_pure_ridge_recovers_linear_relation():
    x = [[i * 0.1, (i % 5) * 1.0] for i in range(60)]
    y = [3 + 2 * a - b for a, b in x]
    m = PureRidge(alpha=1e-9).fit(x, y)
    assert m.predict([[1.0, 2.0]])[0] == pytest.approx(3.0, abs=1e-6)


def test_pure_logistic_agrees_with_sklearn():
    lm = pytest.importorskip("sklearn.linear_model")
    x, y = labelled()
    pure = PureLogistic(l2=1.0).fit(x, y)
    p_pure = pure.predict_proba(x)
    assert pm.roc_auc(y, p_pure) > 0.85
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    sk = make_pipeline(StandardScaler(), lm.LogisticRegression(max_iter=2000)).fit(x, y)
    p_sk = sk.predict_proba(x)[:, 1]
    assert max(abs(a - b) for a, b in zip(p_pure, p_sk)) < 0.02


def test_kmeans_and_robust_anomaly():
    rng = random.Random(4)
    pts = [[rng.gauss(0, 0.2), rng.gauss(0, 0.2)] for _ in range(50)] + [[rng.gauss(5, 0.2), rng.gauss(5, 0.2)] for _ in range(50)]
    km = PureKMeans(k=2, seed=1).fit(pts)
    assert len(set(km.labels[:50])) == 1 and len(set(km.labels[50:])) == 1 and km.labels[0] != km.labels[60]
    rz = RobustZAnomaly().fit(pts[:50])
    s = rz.score([[0, 0], [9, 9]])
    assert s[1] > s[0]


def test_make_model_requires_sklearn_for_ensembles(monkeypatch):
    import app.engines.prediction.models as mod

    monkeypatch.setattr(mod, "_SK_STATUS", {"available": False, "error": "OSError: blocked by policy"})
    with pytest.raises(mod.ModelUnavailable, match="blocked by policy"):
        make_model("classification", "random_forest")
    assert isinstance(make_model("classification", "logistic"), PureLogistic)  # graceful pure-Python fallback


# ------------------------------------------------------------------ validation
def test_chronological_split_has_purge_gaps():
    sp = chronological_split(1000, 0.25, 0.15, gap=10)
    assert sp["train"].stop + 10 == sp["validation"].start
    assert sp["validation"].stop <= sp["test"].start - 10
    assert sp["test"].stop == 1000


def test_walk_forward_is_expanding_and_ordered():
    folds = walk_forward_splits(1000, 4, 0.4, gap=5)
    assert len(folds) == 4
    for tr, te in folds:
        assert tr.start == 0 and tr.stop + 5 == te.start
    assert folds[0][0].stop < folds[-1][0].stop


def test_permutation_importance_ranks_informative_feature():
    x, y = labelled()
    m = PureLogistic().fit(x, y)
    imp = permutation_importance(m.predict_proba, x, y, lambda a, b: pm.roc_auc(a, b), ["x0", "x1", "x2"])
    assert imp[0]["feature"] in ("x0", "x1") and imp[-1]["feature"] == "x2"


# ------------------------------------------------------------------ fraud engine
T0 = datetime(2026, 3, 2, 12, 0)


def tx(minutes, amount, acct=1, **kw):
    base = {"timestamp": T0 + timedelta(minutes=minutes), "amount": amount, "from_account_id": acct, "to_account_id": None,
            "counterparty_name": "Shop", "origin_country": "US", "home_country": "US", "channel": "card", "merchant_category": "grocery"}
    base.update(kw)
    return base


def codes(ind):
    return {i["code"] for i in ind}


def test_fraud_rules_fire_on_crafted_patterns():
    e = BehaviouralFraudEngine()
    for i in range(30):
        e.process(tx(i * 600, 40 + (i % 5)))
    _, ind = e.process(tx(30 * 600, 4500))
    assert "F2_AMOUNT_SPIKE" in codes(ind)
    e2 = BehaviouralFraudEngine()
    hits = [e2.process(tx(k, 10.0, acct=2, counterparty_name="X"))[1] for k in range(6)]
    assert "F3_VELOCITY_1H" in codes(hits[-1]) and "F6_REPEATED_TXN" in codes(hits[-1])
    e3 = BehaviouralFraudEngine()
    for i in range(8):
        e3.process(tx(i * 1440, 30, acct=3))
    _, ind = e3.process(tx(7 * 1440 + 30, 30, acct=3, origin_country="TH"))  # 30 minutes after a US card payment
    assert {"F7_NEW_COUNTRY", "F8_IMPOSSIBLE_TRAVEL"} <= codes(ind)


def test_fraud_features_do_not_leak_current_transaction():
    e = BehaviouralFraudEngine()
    f1, _ = e.process(tx(0, 100))
    assert f1[2] == 0 and f1[3] == 0  # counts exclude the transaction being scored


def test_fraud_scoring_bands():
    cfg = merged_config({"alert_threshold": 55})
    assert cfg["alert_threshold"] == 55
    s = combine_score(25, 0.99, 0.9, cfg)
    assert s == pytest.approx(min(100, 25 + 29.7 + 36))
    assert priority_for(85, cfg) == "critical" and priority_for(40, cfg) == "low"


# ------------------------------------------------------------------ AML engine
def test_aml_rules_detect_each_typology():
    t0 = datetime(2026, 5, 4, 10)
    txs = []
    n = iter(range(1, 10_000))
    for k in range(4):  # structuring into account 1
        txs.append(Tx(next(n), t0 + timedelta(days=k), 9_400.0, None, 1, "cash", None, "US", None))
    txs.append(Tx(next(n), t0, 50_000, 7, 2, "wire", None, "US", None))  # pass-through via account 2
    txs.append(Tx(next(n), t0 + timedelta(hours=10), 48_000, 2, None, "wire", "HK", "US", "B"))
    for k in range(9):  # fan-in to account 3
        txs.append(Tx(next(n), t0 + timedelta(hours=k), 1_500, 100 + k, 3, "p2p", None, "US", None))
    for k in range(9):  # fan-out from account 4
        txs.append(Tx(next(n), t0 + timedelta(hours=k), 1_500, 4, None, "wire", "US", "US", f"P{k}"))
    txs.append(Tx(next(n), t0, 7_000, 5, None, "wire", "IR", "US", "Z"))  # high-risk jurisdiction
    for k in range(4):  # round amounts
        txs.append(Tx(next(n), t0 + timedelta(days=k), 5_000.0, 6, None, "wire", "US", "US", "R"))
    a, b, c = 20, 21, 22  # round trip
    txs += [Tx(next(n), t0, 20_000, a, b, "wire", None, "US", None), Tx(next(n), t0 + timedelta(days=1), 19_500, b, c, "wire", None, "US", None),
            Tx(next(n), t0 + timedelta(days=2), 19_200, c, a, "wire", None, "US", None)]
    txs += [Tx(next(n), t0 - timedelta(days=200), 50, 30, None, "card", None, "US", None),  # dormant then burst
            Tx(next(n), t0, 6_000, 30, None, "wire", "AE", "US", "Q")]
    res = run_rules(txs, declared_volume={2: 1_000.0})
    c_ = res["counts"]
    assert c_["structuring"] == 1 and c_["rapid_movement"] >= 1 and c_["fan_in"] == 1 and c_["fan_out"] == 1
    assert c_["high_risk_jurisdiction"] == 1 and c_["round_amounts"] >= 1 and c_["round_trip"] == 1
    assert c_["dormant_reactivation"] == 1 and c_["profile_deviation"] >= 1
    hit = next(h for h in res["hits"] if h["rule_key"] == "structuring")
    assert hit["account_id"] == 1 and len(hit["transaction_ids"]) == 4 and "reporting threshold" in hit["explanation"]


def test_aml_rule_can_be_disabled_and_reconfigured():
    t0 = datetime(2026, 5, 4)
    txs = [Tx(i, t0 + timedelta(days=i), 9_400.0, None, 1, "cash", None, "US", None) for i in range(4)]
    assert run_rules(txs, {"structuring": {"enabled": False}})["counts"]["structuring"] == 0
    assert run_rules(txs, {"structuring": {"min_count": 5}})["counts"]["structuring"] == 0


def test_entity_scoring_components_are_attributable():
    r = score_entity({"kyc_risk": "high", "country": "IR", "pep": True, "industry": "money services"},
                     [{"score": 80, "window_end": datetime(2026, 1, 1)}], datetime(2026, 1, 1), ["IR"])
    assert r["score"] == pytest.approx(sum(c["points"] for c in r["components"]))
    assert r["category"] == category_for(r["score"]) and r["category"] in ("high", "very_high")


# ------------------------------------------------------------------ screening
def test_name_normalisation_and_jaro_winkler():
    assert normalize("  Bänk Mélli, Iran LTD. ") == "BANK MELLI IRAN"
    assert jaro_winkler("MARTHA", "MARHTA") == pytest.approx(0.9611, abs=1e-4)
    assert jaro_winkler("ABC", "ABC") == 1.0 and jaro_winkler("", "ABC") == 0.0
    s, method = similarity(normalize("Iran Bank Melli"), normalize("Bank Melli Iran"))
    assert s == pytest.approx(1.0)


def test_watchlist_index_aliases_and_threshold():
    idx = WatchlistIndex("v1")
    idx.add(1, [normalize("ISLAMIC REVOLUTIONARY GUARD CORPS"), normalize("IRGC")], {"name": "ISLAMIC REVOLUTIONARY GUARD CORPS"})
    idx.add(2, [normalize("John Smith")], {"name": "JOHN SMITH"})
    assert idx.screen("IRGC")[0]["entry_id"] == 1
    assert idx.screen("Jon Smith", 0.85)[0]["entry_id"] == 2
    assert idx.screen("Completely Different Name", 0.88) == []
