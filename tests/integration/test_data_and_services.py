"""Integration tests: ingestion, quality reports, services (portfolio, risk, backtest, ML, fraud, AML, screening, cases, reports)."""
import io
import json
from datetime import date

import pytest
from sqlalchemy import func, select

from app.extensions import db
from app.models import (AMLAlert, Asset, FraudAlert, InvestigationCase, ModelVersion, PriceBar, ScreeningResult, Transaction,
                        WatchlistEntry)
from app.services import (aml_service, backtest_service, case_service, data_service, fraud_service, ml_service,
                          portfolio_service, report_service, risk_service, screening_service)
from app.services.common import set_setting
from app.utilities.http import ApiError


class Upload(io.BytesIO):
    def __init__(self, text, filename="file.csv"):
        super().__init__(text.encode())
        self.filename = filename


# ------------------------------------------------------------------ ingestion
def test_price_upsert_is_idempotent_and_applies_revisions(ctx):
    a = db.session.execute(select(Asset).where(Asset.symbol == "SYN-EQ1")).scalar_one()
    src = a.source
    last = db.session.execute(select(PriceBar).where(PriceBar.asset_id == a.id).order_by(PriceBar.date.desc())).scalars().first()
    bar = {"date": last.date, "open": last.open, "high": last.high, "low": last.low, "close": last.close, "adj_close": last.adj_close, "volume": last.volume}
    rep = data_service.upsert_price_bars(a, [bar], src, None)
    assert rep["unchanged"] == 1 and rep["inserted"] == 0
    rep = data_service.upsert_price_bars(a, [dict(bar, adj_close=last.adj_close * 0.99)], src, None)
    assert rep["updated"] == 1
    rep = data_service.upsert_price_bars(a, [dict(bar, close=-1)], src, None)
    assert rep["invalid"] == 1


def test_transaction_csv_import_quality_and_duplicate_file(ctx, users):
    text = ("external_id,timestamp,from_account,to_account,amount,currency,channel\n"
            "U1,2026-11-02T09:15:00,ACC-1,ACC-2,100.5,USD,wire\n"
            "U2,not-a-date,ACC-1,ACC-2,5,USD,wire\n"
            "U3,2026-11-02T10:00:00,ACC-1,,-5,USD,card\n"
            "U1,2026-11-02T09:15:00,ACC-1,ACC-2,100.5,USD,wire\n"
            "U4,2026-11-03,ACC-2,ACC-1,42,USD,p2p\n")
    r = data_service.import_transactions(Upload(text), None, users["admin"].id)
    q = r["quality_report"]
    assert r["status"] == "partial" and r["rows_inserted"] == 2
    assert q["rows_invalid"] == 2 and q["duplicates_in_file"] == 1 and len(q["invalid_examples"]) == 2
    again = data_service.import_transactions(Upload(text), None, users["admin"].id)
    assert again["status"] == "skipped"


def test_import_rejects_bad_files(ctx, users):
    with pytest.raises(ApiError):
        data_service.import_transactions(Upload("a,b\n1,2\n"), None, users["admin"].id)
    with pytest.raises(ApiError):
        data_service.import_transactions(Upload("x", "data.exe"), None, users["admin"].id)
    ibm = ("Timestamp,From Bank,Account,To Bank,Account,Amount Received,Receiving Currency,Amount Paid,Payment Currency,Payment Format,Is Laundering\n"
           "2022/09/01 00:20,10,8000EBD30,10,8000EBD30,3697.34,US Dollar,3697.34,US Dollar,Reinvestment,0\n")
    r = data_service.import_transactions(Upload(ibm), None, users["admin"].id)
    assert r["status"] == "success" and r["rows_inserted"] == 1


def test_price_csv_import_validates_ohlc(ctx, users):
    text = "date,open,high,low,close,volume\n2026-12-14,100,101.5,99.2,101.1,1000\n2026-12-15,101,99,100,100.5,900\n2026-12-16,100.9,103.2,100.7,103,1400\n"
    r = data_service.import_prices(Upload(text), "USRTEST", "User test", "equity", users["admin"].id)
    assert r["rows_inserted"] == 2 and r["rows_invalid"] == 1


def test_reference_datasets_loaded(ctx):
    assert data_service.generate_synthetic_transactions()["status"] == "skipped"  # idempotent
    assert db.session.scalar(select(func.count(Transaction.id)).where(Transaction.dataset_key == "synthetic_aml")) > 5000
    assert risk_service.count_exposures() == 1000


# ------------------------------------------------------------------ portfolio / risk / backtest
@pytest.fixture()
def portfolio(ctx, users):
    import uuid

    u = users["risk_analyst"]
    p = portfolio_service.create_portfolio(u, "P-" + uuid.uuid4().hex[:6], "", "model", "SYN-ETF")
    for sym, q in (("SYN-EQ1", 100), ("SYN-EQ2", 150), ("SYN-ETF", 200)):
        portfolio_service.add_trade(p.id, u, sym, "BUY", q, date(2022, 6, 1))
    return p, u


def test_portfolio_snapshot_and_timeseries(portfolio):
    p, u = portfolio
    s = portfolio_service.snapshot(p.id, u)
    assert len(s["holdings"]) == 3 and sum(h["weight"] for h in s["holdings"]) == pytest.approx(1.0, abs=1e-4)
    ts = portfolio_service.timeseries(p.id, u)
    assert ts["index"][0] == 100.0 and "1M" in ts["period_returns"] and ts["benchmark"]["symbol"] == "SYN-ETF"
    with pytest.raises(ApiError):
        portfolio_service.add_trade(p.id, u, "SYN-EQ1", "SELL", 10_000, date(2023, 1, 3))
    with pytest.raises(ApiError):
        portfolio_service.add_trade(p.id, u, "SYN-EQ1", "BUY", 1, date(2099, 1, 1))


def test_access_control_on_portfolios(portfolio, users):
    p, _ = portfolio
    with pytest.raises(ApiError) as e:
        portfolio_service.snapshot(p.id, users["research_analyst"])
    assert e.value.status == 403
    assert portfolio_service.snapshot(p.id, users["admin"])["portfolio"]["id"] == p.id


def test_paper_trading_uses_simulated_cash(ctx, users):
    u = users["research_analyst"]
    p = portfolio_service.create_portfolio(u, "Paper test", "", "paper", "SYN-ETF", 10_000)
    t = portfolio_service.add_trade(p.id, u, "SYN-ETF", "BUY", 10, paper=True)
    assert t["paper"] and "Simulated" in t["price_source"]
    with pytest.raises(ApiError, match="Insufficient paper cash"):
        portfolio_service.add_trade(p.id, u, "SYN-ETF", "BUY", 1_000_000, paper=True)


def test_risk_compute_stress_and_report(portfolio):
    p, u = portfolio
    r = risk_service.compute(p.id, u, 0.95, 1, 252, 2000)
    s = r["summary"]
    assert 0 < s["historical_var"] < 0.2 and s["historical_es"] >= s["historical_var"]
    assert sum(c["pct_of_risk"] for c in r["contributions"]) == pytest.approx(1.0, abs=1e-4)
    st = risk_service.stress(p.id, u, ["equity_down_20", "worst_20d_window"])
    assert {x["key"] for x in st["results"]} == {"equity_down_20", "worst_20d_window"}
    rep = risk_service.generate_report(p.id, u)
    assert rep["recommendations"] and rep["data_freshness"]


def test_risk_ignores_benchmark_without_prices(ctx, users):
    """Regression: after an offline setup the default benchmark (VTI) has no prices; risk must still run on the holdings."""
    import uuid

    u = users["risk_analyst"]
    p = portfolio_service.create_portfolio(u, "NB-" + uuid.uuid4().hex[:6], "", "model", "VTI")
    for sym, q in (("SYN-EQ1", 100), ("SYN-EQ2", 150)):
        portfolio_service.add_trade(p.id, u, sym, "BUY", q, date(2022, 6, 1))
    inp = portfolio_service.risk_inputs(p.id, u)
    assert inp["benchmark"] is None and len(inp["dates"]) >= 200
    r = risk_service.compute(p.id, u, 0.95, 1, 252, 1000)
    assert r["summary"]["historical_var"] > 0 and r["portfolio_beta"] is None


def test_backtest_service_persists_and_compares(ctx, users):
    u = users["research_analyst"]
    a = backtest_service.run(u, {"strategy": "sma_crossover", "symbols": ["SYN-EQ1"], "parameters": {"fast": 20, "slow": 60}})
    b = backtest_service.run(u, {"strategy": "multi_factor", "symbols": ["SYN-EQ1", "SYN-EQ2", "SYN-ETF"], "parameters": {"top_n": 1},
                                 "stop_loss_pct": 0.2})
    assert a["equity_curve"] and a["data_provenance"]["instruments"]["SYN-EQ1"]["data_nature"] == "synthetic"
    c = backtest_service.compare([a["id"], b["id"]])
    assert len(c["series"]) == 2 and len(c["table"]) == 2
    with pytest.raises(ApiError):
        backtest_service.run(u, {"strategy": "sma_crossover", "symbols": ["SYN-EQ1", "SYN-EQ2"]})


# ------------------------------------------------------------------ ML
@pytest.mark.parametrize("payload", [
    {"task": "return_forecast", "symbol": "SYN-EQ1", "algorithm": "ridge", "horizon": 5},
    {"task": "volatility_forecast", "symbol": "SYN-ETF", "algorithm": "har", "horizon": 10},
    {"task": "volatility_forecast", "symbol": "SYN-ETF", "algorithm": "ewma", "horizon": 10},
    {"task": "trend_classification", "symbol": "SYN-EQ2", "algorithm": "logistic", "horizon": 21},
    {"task": "regime_detection", "symbol": "SYN-EQ1", "algorithm": "kmeans"},
    {"task": "asset_risk_clustering", "algorithm": "kmeans"},
    {"task": "credit_pd", "algorithm": "logistic"},
    {"task": "anomaly_detection", "dataset": "synthetic_aml", "algorithm": "robust_z"},
])
def test_training_workflows_produce_versioned_models(ctx, users, payload):
    m = ml_service.train(users["admin"], dict(payload))
    assert m["status"] == "active" and m["version"] >= 1 and m["metrics"]
    if payload["task"] in ("return_forecast", "trend_classification", "volatility_forecast"):
        assert m["test_period"][0] > m["train_period"][1]  # chronological, purged split
        assert m["baseline_metrics"]


def test_sklearn_models_and_prediction_reload(ctx, users):
    pytest.importorskip("sklearn")
    m = ml_service.train(users["admin"], {"task": "trend_classification", "symbol": "SYN-EQ1", "algorithm": "gradient_boosting", "horizon": 10})
    assert m["backend"] == "scikit-learn"
    p = ml_service.predict_latest(m["id"])
    assert 0 <= p["probability"] <= 1
    assert ml_service.drift(m["id"])["features"]
    f = ml_service.train(users["admin"], {"task": "fraud_classification", "dataset": "synthetic_aml", "algorithm": "gradient_boosting"})
    assert f["metrics"]["pr_auc"] > f["baseline_metrics"]["constant_prior"]["pr_auc"]
    assert "threshold_selection" in f["metrics"]


def test_invalid_training_requests(ctx, users):
    for bad in ({"task": "nope"}, {"task": "return_forecast", "symbol": "SYN-EQ1", "algorithm": "kmeans"},
                {"task": "return_forecast", "symbol": "SYN-EQ1", "horizon": 999}):
        with pytest.raises(ApiError):
            ml_service.train(users["admin"], bad)


# ------------------------------------------------------------------ fraud / AML / screening / cases
def test_fraud_run_preserves_analyst_decisions(ctx, users):
    u = users["compliance_analyst"]
    r = fraud_service.run_detection(u, "synthetic_aml", use_model=False)
    assert r["transactions_scored"] > 1000 and r["alerts_created"] > 0
    assert r["evaluation"]["labelled_frauds"] > 0 and "SYNTHETIC" in r["evaluation"]["label_note"]
    a = db.session.execute(select(FraudAlert).order_by(FraudAlert.score.desc())).scalars().first()
    fraud_service.update_alert(a.id, u, "closed_false_positive", "checked with customer")
    r2 = fraud_service.run_detection(u, "synthetic_aml", use_model=False)
    assert r2["alerts_created"] == 0 and db.session.get(FraudAlert, a.id).status == "closed_false_positive"
    with pytest.raises(ApiError):
        fraud_service.update_alert(a.id, u, "invented_status")


def test_aml_run_alerts_and_entity_scores(ctx, users):
    r = aml_service.run_monitoring(users["compliance_analyst"], "synthetic_aml")
    assert r["alerts_created"] > 0 and r["evaluation"]["transaction_recall"] > 0.5
    prof = aml_service.customer_profile(db.session.execute(select(AMLAlert.customer_id).where(AMLAlert.customer_id.is_not(None))).scalars().first())
    assert prof["customer"]["risk_components"] and prof["aml_alerts"]


def test_screening_outcome_states(ctx, users):
    u = users["compliance_analyst"]
    set_setting("watchlist_version", {})
    db.session.commit()
    screening_service.invalidate_index()
    assert screening_service.screen(u, "Anyone")["status"] == "source_unavailable"
    db.session.add(WatchlistEntry(source_key="ofac_sdn", uid="1", name="BANK MELLI IRAN", entry_type="entity", programs="IRAN",
                                  aliases=["MELLI BANK"], normalized_names=["BANK MELLI IRAN", "MELLI BANK"], list_version="t1"))
    set_setting("watchlist_version", {"ofac_sdn": "t1", "loaded_at": "2026-12-18T00:00:00Z"})
    db.session.commit()
    screening_service.invalidate_index()
    hit = screening_service.screen(u, "Bank Meli Iran")
    assert hit["status"] == "potential_match" and hit["disposition"] == "unresolved"
    miss = screening_service.screen(u, "Totally Unrelated Person")
    assert miss["status"] == "no_potential_match" and "NOT a clearance" in miss["interpretation"]
    with pytest.raises(ApiError):
        screening_service.set_disposition(hit["id"], u, "reviewed_non_match", "short")
    d = screening_service.set_disposition(hit["id"], u, "confirmed_match", "Matched on name and registered address.")
    assert d["disposition"] == "confirmed_match"
    with pytest.raises(ApiError):
        screening_service.set_disposition(miss["id"], u, "confirmed_match", "cannot disposition a no-hit")


def test_case_lifecycle_and_audit_trail(ctx, users):
    u = users["compliance_analyst"]
    alert = db.session.execute(select(AMLAlert)).scalars().first()
    if alert is None:
        aml_service.run_monitoring(u, "synthetic_aml")
        alert = db.session.execute(select(AMLAlert)).scalars().first()
    c = case_service.create_from_alert(u, "aml_alert", alert.id)
    assert c["links"] and c["events"][0]["event_type"] == "created"
    case_service.add_note(c["id"], u, "Requested source-of-funds documents.")
    with pytest.raises(ApiError):
        case_service.update_case(c["id"], u, {"status": "closed"})
    with pytest.raises(ApiError):
        case_service.decide(c["id"], u, "false_positive", "too short")
    done = case_service.decide(c["id"], u, "false_positive", "Activity explained by documented payroll arrangement.")
    assert done["status"] == "closed" and db.session.get(AMLAlert, alert.id).status == "closed_false_positive"
    types = [e["event_type"] for e in done["events"]]
    assert {"created", "record_linked", "note_added", "decision_recorded", "status_changed"} <= set(types)


@pytest.mark.parametrize("rtype,fmt", [("executive", "pdf"), ("fraud_alerts", "csv"), ("data_quality", "json"), ("model", "pdf")])
def test_report_generation_formats(ctx, users, rtype, fmt):
    params = {}
    if rtype == "model":
        params["model_id"] = db.session.execute(select(ModelVersion.id)).scalars().first()
        assert params["model_id"], f"no models present (count={db.session.query(ModelVersion).count()})"
    art = report_service.generate(rtype, fmt, params, users["admin"])
    path, _ = report_service.artifact_path(art["id"], users["admin"])
    data = path.read_bytes()
    assert art["sha256"] and data
    if fmt == "pdf":
        assert data.startswith(b"%PDF")
    elif fmt == "json":
        assert json.loads(data)["disclaimer"]
    else:
        assert b"not advice" in data.splitlines()[0]
    if rtype in ("fraud_alerts", "model"):
        denied = "fraud_alerts" if rtype == "fraud_alerts" else "aml_case"
        with pytest.raises(ApiError):  # viewers lack fraud:read / cases:read
            report_service.generate(denied, fmt, {}, users["viewer"])
