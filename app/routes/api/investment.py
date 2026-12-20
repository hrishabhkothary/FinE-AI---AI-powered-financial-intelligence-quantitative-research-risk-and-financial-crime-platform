"""Backtesting, portfolio, optimisation, risk and credit endpoints."""
from __future__ import annotations

from datetime import date, timedelta

from flask import request
from flask_login import current_user

from ...engines.portfolio import analytics as pa
from ...engines.portfolio.optimizer import OptimizationError, optimize
from ...engines.risk.stress import SCENARIO_LIBRARY, SCENARIO_TYPES
from ...security.guards import api_permission, rate_limit
from ...services import backtest_service as bs
from ...services import market_service as ms
from ...services import portfolio_service as ps
from ...services import risk_service as rs
from ...services.common import audit
from ...utilities.http import (ApiError, body_json, ok, page_meta, pagination_args, v_date, v_num, v_str, v_symbol,
                               v_symbols)
from . import api_bp


# ------------------------------------------------------------------ backtesting
@api_bp.get("/strategies")
@api_permission("market:read")
def strategies():
    """Strategy catalogue with parameter specifications."""
    return ok(bs.catalog())


@api_bp.post("/backtests")
@api_permission("research:run")
@rate_limit("backtest", 30)
def run_backtest():
    """Run and store a backtest: {strategy, symbols, parameters, start_date, end_date, initial_capital,
    commission_bps, slippage_bps, stop_loss_pct, take_profit_pct, benchmark}."""
    return ok(bs.run(current_user, body_json()), 201)


@api_bp.get("/backtests")
@api_permission("market:read")
def list_backtests():
    """Stored backtest runs (paginated)."""
    items, p = bs.list_runs(*pagination_args())
    return ok(items, **page_meta(p))


@api_bp.get("/backtests/<int:run_id>")
@api_permission("market:read")
def get_backtest(run_id):
    """Full backtest result: metrics, equity curve, trades, assumptions."""
    return ok(bs.get_run(run_id))


@api_bp.delete("/backtests/<int:run_id>")
@api_permission("research:run")
def delete_backtest(run_id):
    """Delete a stored backtest."""
    bs.delete_run(run_id)
    return ok({"deleted": run_id})


@api_bp.post("/backtests/compare")
@api_permission("market:read")
def compare_backtests():
    """Compare 2-6 runs: {ids: [..]}."""
    ids = body_json().get("ids") or []
    try:
        ids = [int(i) for i in ids]
    except (TypeError, ValueError):
        raise ApiError("ids must be integers.", 422, "validation_error")
    return ok(bs.compare(ids))


@api_bp.get("/signals/latest")
@api_permission("market:read")
def latest_signals():
    """Current signal of reference strategies per instrument (no orders are placed)."""
    return ok(bs.latest_signals())


# ------------------------------------------------------------------ portfolios
@api_bp.get("/portfolios")
@api_permission("portfolio:read")
def portfolios():
    """Portfolios visible to the user."""
    return ok(ps.list_portfolios(current_user))


@api_bp.post("/portfolios")
@api_permission("portfolio:write")
def create_portfolio():
    """Create a portfolio: {name, description, portfolio_type (model|paper), benchmark, initial_cash}."""
    b = body_json()
    p = ps.create_portfolio(current_user, v_str(b, "name", True, max_len=120), v_str(b, "description", default="", max_len=2000),
                            v_str(b, "portfolio_type", default="model", choices=("model", "paper")),
                            b.get("benchmark"), v_num(b, "initial_cash", default=0.0, lo=0, hi=1e10))
    return ok({"id": p.id, "name": p.name}, 201)


@api_bp.get("/portfolios/<int:pid>")
@api_permission("portfolio:read")
def portfolio_snapshot(pid):
    """Holdings, P&L, allocation and concentration."""
    return ok(ps.snapshot(pid, current_user))


@api_bp.delete("/portfolios/<int:pid>")
@api_permission("portfolio:write")
def archive_portfolio(pid):
    """Archive (soft-delete) a portfolio."""
    ps.archive_portfolio(pid, current_user)
    return ok({"archived": pid})


@api_bp.get("/portfolios/<int:pid>/performance")
@api_permission("portfolio:read")
def portfolio_perf(pid):
    """Valuation history, time-weighted index, drawdown and benchmark comparison."""
    return ok(ps.timeseries(pid, current_user, v_date(request.args, "start")))


@api_bp.get("/portfolios/<int:pid>/trades")
@api_permission("portfolio:read")
def portfolio_trades(pid):
    """Trade blotter."""
    return ok(ps.list_trades(pid, current_user))


@api_bp.post("/portfolios/<int:pid>/trades")
@api_permission("portfolio:write")
def add_trade(pid):
    """Record a trade or paper trade: {symbol, side, quantity, trade_date, price, fees, notes, paper}.
    Paper trades are simulated fills at the latest stored close - no real order is ever placed."""
    b = body_json()
    res = ps.add_trade(pid, current_user, v_symbol(b.get("symbol")), v_str(b, "side", True, choices=("BUY", "SELL", "buy", "sell")),
                       v_num(b, "quantity", True, lo=1e-9, hi=1e12), v_date(b, "trade_date"),
                       v_num(b, "price", lo=1e-12, hi=1e12), v_num(b, "fees", default=0.0, lo=0, hi=1e9),
                       v_str(b, "notes", default="", max_len=400), bool(b.get("paper")))
    return ok(res, 201)


@api_bp.delete("/portfolios/<int:pid>/trades/<int:tid>")
@api_permission("portfolio:write")
def delete_trade(pid, tid):
    """Delete a (non-paper) trade; holdings are re-derived and validated."""
    ps.delete_trade(pid, tid, current_user)
    return ok({"deleted": tid})


@api_bp.get("/portfolios/<int:pid>/correlation")
@api_permission("portfolio:read")
def portfolio_corr(pid):
    """Correlation matrix of current holdings."""
    inp = ps.risk_inputs(pid, current_user, int(request.args.get("lookback", 252)))
    out = pa.correlation_table({s: inp["returns"][s] for s in inp["symbols"]})
    out["period"] = [inp["dates"][0], inp["dates"][-1]]
    return ok(out)


# ------------------------------------------------------------------ optimisation
@api_bp.post("/optimize")
@api_permission("research:run")
@rate_limit("optimize", 30)
def run_optimization():
    """Allocate across assets: {symbols, method, min_weight, max_weight, lookback, shrinkage, risk_free}."""
    b = body_json()
    syms = v_symbols(b, "symbols", 2, 25)
    method = v_str(b, "method", default="max_sharpe", choices=("equal_weight", "inverse_volatility", "min_variance",
                                                               "max_sharpe", "risk_parity"))
    lookback = int(v_num(b, "lookback", default=756, lo=60, hi=3000, integer=True))
    rf_info = ms.risk_free_rate()
    rf = v_num(b, "risk_free", default=rf_info["rate"], lo=-0.05, hi=0.25)
    dates, closes, meta = ms.calendar_closes(syms, date.today() - timedelta(days=int(lookback * 1.6) + 30))
    rdates, rets = pa.aligned_returns(dates, closes, lookback)
    try:
        res = optimize(syms, [rets[s] for s in syms], method, v_num(b, "min_weight", default=0.0, lo=0, hi=0.5),
                       v_num(b, "max_weight", default=0.6, lo=0.05, hi=1.0), rf,
                       v_num(b, "shrinkage", default=0.1, lo=0, hi=1))
    except OptimizationError as exc:
        raise ApiError(str(exc), 422, "optimization_error")
    res.update({"period": [rdates[0], rdates[-1]] if rdates else None, "risk_free_source": rf_info,
                "data": {s: {"source": meta[s]["source"], "as_of": meta[s]["as_of"], "data_nature": meta[s]["data_nature"]}
                         for s in syms}})
    audit("research.optimize", "symbols", ",".join(syms), {"method": method}, commit=True)
    return ok(res)


@api_bp.post("/optimize/create-portfolio")
@api_permission("portfolio:write")
def create_from_weights():
    """Create a model portfolio from weights: {name, weights:{SYM: w}, capital}."""
    b = body_json()
    weights = b.get("weights") or {}
    if not isinstance(weights, dict) or not weights:
        raise ApiError("weights must be a non-empty object.", 422, "validation_error")
    w = {v_symbol(k): float(v) for k, v in weights.items()}
    return ok(ps.create_from_weights(current_user, v_str(b, "name", True, max_len=120), w,
                                     v_num(b, "capital", default=100_000, lo=1000, hi=1e10)), 201)


# ------------------------------------------------------------------ risk
@api_bp.get("/risk/scenarios")
@api_permission("risk:read")
def scenarios():
    """Pre-defined stress scenarios and supported custom scenario types."""
    return ok({"library": SCENARIO_LIBRARY, "types": sorted(SCENARIO_TYPES)})


@api_bp.post("/risk/<int:pid>/compute")
@api_permission("risk:read")
@rate_limit("risk", 30)
def compute_risk(pid):
    """VaR / ES (historical, parametric, Monte Carlo, bootstrap), contributions, betas, correlation."""
    b = body_json()
    return ok(rs.compute(pid, current_user, v_num(b, "confidence", default=0.95, lo=0.8, hi=0.995),
                         int(v_num(b, "horizon", default=1, lo=1, hi=20, integer=True)),
                         int(v_num(b, "lookback", default=252, lo=60, hi=2000, integer=True)),
                         int(v_num(b, "simulations", default=10000, lo=1000, hi=100000, integer=True))))


@api_bp.post("/risk/<int:pid>/stress")
@api_permission("risk:run")
@rate_limit("stress", 30)
def stress(pid):
    """Run stress scenarios: {scenarios: [keys], custom: [{type, ...}]}."""
    b = body_json()
    custom = b.get("custom") or []
    if not isinstance(custom, list) or len(custom) > 10:
        raise ApiError("custom must be a list of at most 10 scenarios.", 422, "validation_error")
    return ok(rs.stress(pid, current_user, b.get("scenarios"), custom))


@api_bp.post("/risk/<int:pid>/reports")
@api_permission("risk:run")
def create_risk_report(pid):
    """Generate and store a full risk report (metrics, stress, recommendations)."""
    b = body_json()
    return ok(rs.generate_report(pid, current_user, v_num(b, "confidence", default=0.95, lo=0.8, hi=0.995),
                                 int(v_num(b, "horizon", default=1, lo=1, hi=20, integer=True)),
                                 int(v_num(b, "lookback", default=252, lo=60, hi=2000, integer=True))), 201)


@api_bp.get("/risk/reports")
@api_permission("risk:read")
def list_risk_reports():
    """Stored risk reports (optionally ?portfolio_id=)."""
    return ok(rs.list_reports(request.args.get("portfolio_id", type=int)))


@api_bp.get("/risk/reports/<int:rid>")
@api_permission("risk:read")
def get_risk_report(rid):
    """One stored risk report."""
    return ok(rs.get_report(rid))


@api_bp.get("/credit/summary")
@api_permission("risk:read")
def credit_summary():
    """Credit portfolio: PD model, EAD, ECL by grade, largest expected losses."""
    return ok(rs.credit_summary())


@api_bp.get("/credit/exposures")
@api_permission("risk:read")
def credit_exposures():
    """Scored credit exposures (paginated, optional ?grade=)."""
    items, p = rs.list_exposures(*pagination_args(), request.args.get("grade"))
    return ok(items, **page_meta(p))
