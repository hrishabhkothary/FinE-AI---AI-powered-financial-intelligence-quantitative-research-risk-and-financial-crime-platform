"""Market-risk analytics, stress testing, risk reports and credit-portfolio views."""
from __future__ import annotations

import math
from datetime import date

from sqlalchemy import func, select

from ..engines.quantitative.mathx import (correlation_matrix, covariance, covariance_matrix, mean, round_or_none,
                                          stdev, variance)
from ..engines.risk import stress as st
from ..engines.risk import var as rv
from ..engines.risk.credit import portfolio_ecl_summary
from ..extensions import db
from ..models import CreditExposure, ModelVersion, RiskReport, StressTestRun
from ..utilities.http import ApiError
from . import market_service as ms
from . import portfolio_service as ps
from .common import audit, get_or_404


def _weights(inp: dict) -> tuple[list[float], float]:
    snap = inp["snapshot"]
    total = snap["total_value"]
    mv = {h["symbol"]: h["market_value"] for h in snap["holdings"]}
    return [mv[s] / total for s in inp["symbols"]], total


def compute(pid: int, user, confidence: float = 0.95, horizon: int = 1, lookback: int = 252, sims: int = 10_000) -> dict:
    if not 0.8 <= confidence <= 0.995:
        raise ApiError("confidence must be between 0.80 and 0.995.", 422, "validation_error")
    if not 1 <= horizon <= 20:
        raise ApiError("horizon must be between 1 and 20 days.", 422, "validation_error")
    inp = ps.risk_inputs(pid, user, lookback)
    w, value = _weights(inp)
    syms = inp["symbols"]
    R = [inp["returns"][s] for s in syms]
    T = len(R[0])
    port = [sum(w[i] * R[i][t] for i in range(len(syms))) for t in range(T)]
    summary = rv.risk_summary(port, confidence, horizon, value)
    cov = covariance_matrix(R) if len(syms) > 1 else [[variance(R[0])]]
    mu = [mean(r) for r in R]
    mc = rv.monte_carlo_var_es(mu, cov, w, confidence, horizon, sims)
    contrib = rv.risk_contributions(w, cov, syms, confidence, value)
    bench = inp["benchmark"]
    betas = {}
    port_beta = None
    if bench and bench in inp["returns"]:
        b = inp["returns"][bench]
        for s in syms:
            betas[s] = round_or_none(rv.beta(inp["returns"][s], b), 4)
        port_beta = round_or_none(rv.beta(port, b), 4)
    corr = correlation_matrix(R) if len(syms) > 1 else [[1.0]]
    long_hist = None
    try:
        inp_long = ps.risk_inputs(pid, user, 1000)
        wl, _ = _weights(inp_long)
        RL = [inp_long["returns"][s] for s in inp_long["symbols"]]
        port_long = [sum(wl[i] * RL[i][t] for i in range(len(wl))) for t in range(len(RL[0]))]
        long_hist = rv.var_backtest(port_long, confidence)
    except ApiError:
        long_hist = {"available": False, "reason": "insufficient history"}
    freshness = [{"symbol": s, "as_of": inp["meta"][s]["as_of"], "source": inp["meta"][s]["source"],
                  "data_nature": inp["meta"][s]["data_nature"]} for s in syms]
    cash_w = 1.0 - sum(w)
    return {
        "portfolio_id": pid, "portfolio_name": inp["snapshot"]["portfolio"]["name"], "portfolio_value": round(value, 2),
        "confidence": confidence, "horizon_days": horizon, "lookback_days": lookback, "observations": T,
        "period": [inp["dates"][0], inp["dates"][-1]], "weights": {s: round(x, 6) for s, x in zip(syms, w)},
        "cash_weight": round(cash_w, 6), "summary": summary,
        "monte_carlo": {"var": round_or_none(mc["var"]), "es": round_or_none(mc["es"]),
                        "var_amount": round_or_none(mc["var"] * value, 2), "es_amount": round_or_none(mc["es"] * value, 2),
                        "simulations": mc["simulations"], "seed": mc["seed"], "histogram": mc["histogram"]},
        "contributions": contrib, "betas": betas, "portfolio_beta": port_beta, "benchmark": bench,
        "correlation": {"labels": syms, "matrix": [[round(x, 4) for x in row] for row in corr]},
        "concentration": inp["snapshot"]["concentration"], "var_backtest": long_hist, "data_freshness": freshness,
        "assumptions": [
            f"Current holdings are applied to the last {T} aligned daily returns (historical simulation of today's portfolio).",
            f"Historical/parametric measures for a {horizon}-day horizon use square-root-of-time scaling (i.i.d. assumption).",
            "Parametric VaR/ES assume normally distributed returns; fat tails make them optimistic in stress periods.",
            f"Monte Carlo: {mc['simulations']:,} multivariate-normal draws (seed {mc['seed']}) from the sample mean/covariance.",
            "Bootstrap: daily portfolio returns resampled with replacement and compounded over the horizon.",
            "Cash is treated as riskless. Prices are end-of-day adjusted closes; FX and crypto are aligned to the benchmark calendar.",
            "VaR is an estimate of loss at a confidence level under these assumptions - it is not a guaranteed maximum loss.",
        ],
    }


def _rate_betas(inp: dict) -> dict:
    """Empirical sensitivity of each asset's daily return to daily changes in the 10Y Treasury yield."""
    try:
        dy = ms.yield_changes(inp["dates"][0])
    except ApiError:
        return {}
    out = {}
    for s in inp["symbols"]:
        pairs = [(dy[d], r) for d, r in zip(inp["dates"], inp["returns"][s]) if d in dy]
        if len(pairs) >= 60:
            x = [p[0] for p in pairs]
            y = [p[1] for p in pairs]
            vx = variance(x)
            out[s] = covariance(x, y) / vx if vx > 0 else None
    return out


def stress(pid: int, user, scenario_keys: list[str] | None = None, custom: list[dict] | None = None,
           lookback: int = 756, persist: bool = True) -> dict:
    inp = ps.risk_inputs(pid, user, lookback)
    from ..models import Asset

    syms = inp["symbols"]
    rate_b = _rate_betas(inp)
    bench = inp["benchmark"]
    w, value = _weights(inp)
    positions = []
    for s in syms:
        a = db.session.execute(select(Asset).where(Asset.symbol == s)).scalar_one()
        b = rv.beta(inp["returns"][s], inp["returns"][bench]) if bench and bench in inp["returns"] else None
        mv = next(h["market_value"] for h in inp["snapshot"]["holdings"] if h["symbol"] == s)
        positions.append({"symbol": s, "value": mv, "asset_class": a.asset_class, "sector": a.sector, "beta": b,
                          "duration_years": a.duration_years, "fx_exposure": a.fx_exposure, "rate_beta": rate_b.get(s),
                          "returns": inp["returns"][s]})
    R = [inp["returns"][s] for s in syms]
    cov = covariance_matrix(R) if len(syms) > 1 else [[variance(R[0])]]
    sig = math.sqrt(max(sum(w[i] * w[j] * cov[i][j] for i in range(len(w)) for j in range(len(w))), 0.0))
    sds = [math.sqrt(max(cov[i][i], 0.0)) for i in range(len(w))]
    corr = correlation_matrix(R) if len(syms) > 1 else [[1.0]]
    floored = math.sqrt(max(sum(w[i] * w[j] * sds[i] * sds[j] * (1.0 if i == j else max(corr[i][j], 0.6))
                                for i in range(len(w)) for j in range(len(w))), 0.0))
    ctx = {"port_sigma": sig, "port_sigma_corr_floor": floored, "confidence": 0.95, "dates": inp["dates"]}
    lib = {s["key"]: s for s in st.SCENARIO_LIBRARY}
    chosen = [lib[k] for k in (scenario_keys or list(lib)) if k in lib] + list(custom or [])
    if not chosen:
        raise ApiError("Select at least one scenario.", 422, "validation_error")
    results = []
    for sc in chosen:
        try:
            r = st.apply_scenario(positions, sc, ctx)
            results.append({"scenario": sc.get("label") or sc.get("key") or sc["type"], "key": sc.get("key", "custom"),
                            "type": sc["type"], **r})
        except (st.StressError, KeyError, ValueError) as exc:
            results.append({"scenario": sc.get("label", sc.get("type")), "key": sc.get("key", "custom"), "type": sc.get("type"),
                            "error": str(exc)})
    out = {"portfolio_id": pid, "portfolio_value": round(value, 2), "results": results,
           "rate_sensitivity_source": "regression on daily changes of the U.S. Treasury 10Y par yield" if rate_b else
           "unavailable (load U.S. Treasury data) - equities receive no rate shock",
           "assumptions": ["Shocks are instantaneous and first-order (no convexity, no second-round effects).",
                           "Market-decline shocks scale with each asset's historical beta to the portfolio benchmark.",
                           "FX shock: value of non-USD exposure changes by -move/(1+move) when the USD strengthens.",
                           "Historical-window replay applies the actual asset returns from the worst window in the lookback.",
                           "Scenario results illustrate sensitivity; they are not predictions of losses."]}
    if persist:
        db.session.add(StressTestRun(portfolio_id=pid, scenarios=[c.get("key", "custom") for c in chosen], results=out,
                                     portfolio_value=value, created_by=user.id))
        audit("risk.stress_test", "portfolio", pid, {"scenarios": len(chosen)})
        db.session.commit()
    return out


def _recommendations(risk: dict, stress_out: dict) -> list[str]:
    recs = []
    conc = risk.get("concentration") or {}
    if (conc.get("top1") or 0) > 0.35:
        recs.append(f"Concentration: the largest position is {conc['top1']:.0%} of invested value - review position limits.")
    top = risk["contributions"][0] if risk["contributions"] else None
    if top and (top["pct_of_risk"] or 0) > 0.5:
        recs.append(f"{top['symbol']} contributes {top['pct_of_risk']:.0%} of portfolio volatility - consider risk budgeting.")
    bt = risk.get("var_backtest") or {}
    if bt.get("available") and bt["exceptions"] > 1.5 * bt["expected"]:
        recs.append(f"VaR back-test: {bt['exceptions']} exceptions vs {bt['expected']} expected - the model may understate risk.")
    worst = min((r for r in stress_out["results"] if "pnl_pct" in r and r.get("pnl_pct") is not None),
                key=lambda r: r["pnl_pct"], default=None)
    if worst and worst["pnl_pct"] < -0.15:
        recs.append(f"Stress: '{worst['scenario']}' implies {worst['pnl_pct']:.1%} - consider hedges or diversification.")
    stale = [f["symbol"] for f in risk["data_freshness"] if f["as_of"] and (date.today() - f["as_of"]).days > 5]
    if stale:
        recs.append(f"Data freshness: refresh prices for {', '.join(stale)} before relying on these figures.")
    if not recs:
        recs.append("No rule-based flags triggered; continue routine monitoring.")
    recs.append("All figures are model estimates for human review - not investment advice.")
    return recs


def generate_report(pid: int, user, confidence: float = 0.95, horizon: int = 1, lookback: int = 252) -> dict:
    risk = compute(pid, user, confidence, horizon, lookback)
    stress_out = stress(pid, user, None, None, persist=False)
    rep = RiskReport(portfolio_id=pid, as_of_date=risk["period"][1], confidence=confidence, horizon_days=horizon,
                     lookback_days=lookback, portfolio_value=risk["portfolio_value"],
                     metrics={"summary": risk["summary"], "monte_carlo": {k: v for k, v in risk["monte_carlo"].items()
                                                                          if k != "histogram"},
                              "portfolio_beta": risk["portfolio_beta"], "var_backtest": risk["var_backtest"],
                              "weights": risk["weights"], "correlation": risk["correlation"]},
                     contributions=risk["contributions"], concentration=risk["concentration"], stress_results=stress_out,
                     assumptions=risk["assumptions"] + stress_out["assumptions"], data_freshness=risk["data_freshness"],
                     recommendations=_recommendations(risk, stress_out), created_by=user.id)
    db.session.add(rep)
    db.session.flush()
    audit("risk.report", "risk_report", rep.id, {"portfolio_id": pid})
    db.session.commit()
    return report_dict(rep)


def report_dict(r: RiskReport) -> dict:
    return {"id": r.id, "portfolio_id": r.portfolio_id, "portfolio_name": r.portfolio.name if r.portfolio else None,
            "as_of_date": r.as_of_date, "confidence": r.confidence, "horizon_days": r.horizon_days,
            "lookback_days": r.lookback_days, "portfolio_value": r.portfolio_value, "metrics": r.metrics,
            "contributions": r.contributions, "concentration": r.concentration, "stress_results": r.stress_results,
            "assumptions": r.assumptions, "data_freshness": r.data_freshness, "recommendations": r.recommendations,
            "created_at": r.created_at}


def list_reports(pid: int | None = None) -> list[dict]:
    q = select(RiskReport).order_by(RiskReport.id.desc()).limit(50)
    if pid:
        q = q.where(RiskReport.portfolio_id == pid)
    return [{"id": r.id, "portfolio_id": r.portfolio_id, "portfolio_name": r.portfolio.name if r.portfolio else None,
             "as_of_date": r.as_of_date, "confidence": r.confidence, "portfolio_value": r.portfolio_value,
             "created_at": r.created_at} for r in db.session.execute(q).scalars()]


def get_report(rid: int) -> dict:
    return report_dict(get_or_404(RiskReport, rid, "Risk report"))


def latest_report_for(pid: int) -> dict | None:
    r = db.session.execute(select(RiskReport).where(RiskReport.portfolio_id == pid).order_by(RiskReport.id.desc())).scalars().first()
    return report_dict(r) if r else None


# ------------------------------------------------------------------ credit
def credit_summary() -> dict:
    rows = db.session.execute(select(CreditExposure)).scalars().all()
    if not rows:
        return {"loaded": False, "message": "No credit exposures loaded. Run Data Sources -> 'Load German Credit'."}
    scored = [r for r in rows if r.pd is not None]
    model = db.session.execute(select(ModelVersion).where(ModelVersion.task == "credit_pd", ModelVersion.status == "active")
                               .order_by(ModelVersion.id.desc())).scalars().first()
    summary = portfolio_ecl_summary([{"risk_grade": r.risk_grade, "ead": r.ead, "ecl": r.ecl, "pd": r.pd,
                                      "default_flag": r.default_flag} for r in scored]) if scored else None
    top = sorted(scored, key=lambda r: -(r.ecl or 0))[:15]
    return {"loaded": True, "exposures": len(rows), "scored": len(scored),
            "observed_default_rate": round(sum(r.default_flag or 0 for r in rows) / len(rows), 4),
            "total_exposure": round(sum(r.exposure_amount for r in rows), 2), "currency": "DEM (Deutsche Mark)",
            "summary": summary, "model": {"id": model.id, "name": model.name, "version": model.version,
                                          "algorithm": model.algorithm, "metrics": model.metrics,
                                          "created_at": model.created_at, "lgd": (model.extra or {}).get("lgd"),
                                          "ccf": (model.extra or {}).get("ccf")} if model else None,
            "top_ecl": [{"id": r.id, "external_id": r.external_id, "pd": round_or_none(r.pd, 4), "grade": r.risk_grade,
                         "ead": r.ead, "ecl": round_or_none(r.ecl, 2), "purpose": (r.attributes or {}).get("purpose"),
                         "duration_months": r.duration_months, "observed_default": r.default_flag} for r in top],
            "disclaimer": "PDs come from a model trained on a small 1994 dataset; ECL = PD x LGD x EAD with configurable "
                          "LGD/CCF assumptions. Illustrative only - not an IFRS 9 / CECL calculation."}


def list_exposures(page: int, per_page: int, grade: str | None = None):
    q = select(CreditExposure).order_by(CreditExposure.ecl.desc().nullslast(), CreditExposure.id)
    if grade:
        q = q.where(CreditExposure.risk_grade == grade)
    p = db.paginate(q, page=page, per_page=per_page, error_out=False)
    return [{"id": r.id, "external_id": r.external_id, "amount": r.exposure_amount, "duration_months": r.duration_months,
             "purpose": (r.attributes or {}).get("purpose"), "pd": round_or_none(r.pd, 4), "grade": r.risk_grade,
             "lgd": r.lgd, "ead": r.ead, "ecl": round_or_none(r.ecl, 2), "observed_default": r.default_flag}
            for r in p.items], p


def count_exposures() -> int:
    return db.session.scalar(select(func.count(CreditExposure.id))) or 0
