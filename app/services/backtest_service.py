"""Strategy backtesting service: validation, execution, persistence, comparison and live signals."""
from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import select

from ..engines.backtesting.engine import BacktestConfig, BacktestError, run_backtest
from ..engines.backtesting.strategies import ParamError, get_strategy, latest_signal, strategy_catalog
from ..extensions import db
from ..models import BacktestRun, BacktestTrade, Strategy
from ..utilities.http import ApiError, v_date, v_num, v_str, v_symbol, v_symbols
from . import market_service as ms
from .common import audit, get_or_404, get_setting

MAX_CURVE_POINTS = 2000


def catalog() -> list[dict]:
    return strategy_catalog()


def run(user, payload: dict) -> dict:
    key = v_str(payload, "strategy", required=True, max_len=40)
    try:
        strat = get_strategy(key)
        params = strat.validate(payload.get("parameters") or {})
    except ParamError as exc:
        raise ApiError(str(exc), 422, "validation_error")
    symbols = v_symbols(payload, "symbols", 2 if strat.multi_asset else 1, 20 if strat.multi_asset else 1)
    start = v_date(payload, "start_date")
    end = v_date(payload, "end_date")
    if start and end and start >= end:
        raise ApiError("start_date must be before end_date.", 422, "validation_error")
    bench_sym = v_symbol(payload.get("benchmark") or get_setting("benchmark_symbol", "VTI"), "benchmark")
    sl = v_num(payload, "stop_loss_pct", lo=0.0, hi=0.95)
    tp = v_num(payload, "take_profit_pct", lo=0.0, hi=5.0)
    rf_info = ms.risk_free_rate()
    rf = v_num(payload, "risk_free_rate", default=None, lo=-0.05, hi=0.25)
    cfg = BacktestConfig(initial_capital=v_num(payload, "initial_capital", default=100_000.0, lo=100, hi=1e10),
                         commission_bps=v_num(payload, "commission_bps", default=5.0, lo=0, hi=500),
                         slippage_bps=v_num(payload, "slippage_bps", default=5.0, lo=0, hi=500),
                         stop_loss_pct=sl or None, take_profit_pct=tp or None,
                         min_trade_weight=v_num(payload, "min_trade_weight", default=0.01, lo=0, hi=0.5),
                         risk_free_annual=rf if rf is not None else rf_info["rate"])
    dates, bars, prov = ms.aligned_bars(symbols, start, end)
    bench_close = None
    try:
        bh = ms.history(bench_sym, start, end)
        bmap, last, bench_close = dict(zip(bh["dates"], bh["close"])), None, []
        for d in dates:
            last = bmap.get(d, last)
            bench_close.append(last)
        if any(x is None for x in bench_close):
            bench_close = None
    except ApiError:
        bench_close = None
    try:
        res = run_backtest(bars, dates, strat, params, cfg, bench_close)
    except BacktestError as exc:
        raise ApiError(str(exc), 422, "backtest_error")
    if bench_close is None:
        res["warnings"].append(f"Benchmark {bench_sym} has no overlapping data; {res['benchmark_label']} used instead.")
    step = max(1, len(res["dates"]) // MAX_CURVE_POINTS)
    idx = list(range(0, len(res["dates"]), step))
    if idx[-1] != len(res["dates"]) - 1:
        idx.append(len(res["dates"]) - 1)
    curve = [[res["dates"][i], res["equity"][i], res["benchmark_equity"][i], res["drawdown"][i], res["exposure"][i]] for i in idx]
    name = payload.get("name") or f"{strat.label} - {', '.join(symbols)}"
    run_row = BacktestRun(name=str(name)[:160], strategy_type=key, parameters=params, symbols=symbols,
                          benchmark_symbol=bench_sym if bench_close else res["benchmark_label"], start_date=dates[0],
                          end_date=dates[-1], initial_capital=cfg.initial_capital, commission_bps=cfg.commission_bps,
                          slippage_bps=cfg.slippage_bps, stop_loss_pct=cfg.stop_loss_pct, take_profit_pct=cfg.take_profit_pct,
                          config=res["config"], metrics=res["metrics"], benchmark_metrics={**res["benchmark_metrics"],
                                                                                           "relative": res["relative"]},
                          equity_curve=curve, assumptions=res["assumptions"], warnings=res["warnings"],
                          data_provenance={"instruments": prov, "risk_free": {**rf_info, "used": cfg.risk_free_annual}},
                          runtime_ms=res["runtime_ms"], created_by=user.id)
    db.session.add(run_row)
    db.session.flush()
    for t in res["trades"] + res["open_trades"]:
        db.session.add(BacktestTrade(run_id=run_row.id, symbol=t["symbol"], side=t["side"],
                                     entry_date=date.fromisoformat(t["entry_date"]), entry_price=t["entry_price"],
                                     exit_date=date.fromisoformat(t["exit_date"]) if t["exit_date"] else None,
                                     exit_price=t["exit_price"], quantity=t["quantity"] or 0.0,
                                     pnl=t["pnl"] if t["pnl"] is not None else t.get("unrealized_pnl"),
                                     return_pct=t["return_pct"], fees=t["fees"], exit_reason=t["exit_reason"],
                                     bars_held=t["bars_held"]))
    if payload.get("save_strategy"):
        db.session.add(Strategy(name=str(name)[:120], strategy_type=key, parameters=params, created_by=user.id))
    audit("backtest.run", "backtest_run", run_row.id, {"strategy": key, "symbols": symbols,
                                                      "total_return": res["metrics"]["total_return"]})
    db.session.commit()
    return run_dict(run_row, full=True)


def run_dict(r: BacktestRun, full: bool = False) -> dict:
    d = {"id": r.id, "name": r.name, "strategy": r.strategy_type, "parameters": r.parameters, "symbols": r.symbols,
         "benchmark": r.benchmark_symbol, "start_date": r.start_date, "end_date": r.end_date,
         "initial_capital": r.initial_capital, "commission_bps": r.commission_bps, "slippage_bps": r.slippage_bps,
         "stop_loss_pct": r.stop_loss_pct, "take_profit_pct": r.take_profit_pct, "metrics": r.metrics,
         "created_at": r.created_at, "runtime_ms": r.runtime_ms}
    if full:
        d.update({"benchmark_metrics": r.benchmark_metrics, "equity_curve": r.equity_curve, "assumptions": r.assumptions,
                  "warnings": r.warnings, "data_provenance": r.data_provenance, "config": r.config,
                  "trades": [{"symbol": t.symbol, "side": t.side, "entry_date": t.entry_date, "entry_price": t.entry_price,
                              "exit_date": t.exit_date, "exit_price": t.exit_price, "quantity": t.quantity, "pnl": t.pnl,
                              "return_pct": t.return_pct, "fees": t.fees, "exit_reason": t.exit_reason,
                              "bars_held": t.bars_held} for t in sorted(r.trades, key=lambda x: x.entry_date)]})
    return d


def list_runs(page: int, per_page: int):
    p = db.paginate(select(BacktestRun).order_by(BacktestRun.id.desc()), page=page, per_page=per_page, error_out=False)
    return [run_dict(r) for r in p.items], p


def get_run(run_id: int) -> dict:
    return run_dict(get_or_404(BacktestRun, run_id, "Backtest run"), full=True)


def delete_run(run_id: int) -> None:
    r = get_or_404(BacktestRun, run_id, "Backtest run")
    db.session.delete(r)
    audit("backtest.delete", "backtest_run", run_id)
    db.session.commit()


def compare(ids: list[int]) -> dict:
    if not 2 <= len(ids) <= 6:
        raise ApiError("Select between 2 and 6 runs to compare.", 422, "validation_error")
    runs = [get_or_404(BacktestRun, i, "Backtest run") for i in ids]
    labels = sorted({p[0] for r in runs for p in r.equity_curve})
    series = []
    for r in runs:
        m = {p[0]: p[1] for p in r.equity_curve}
        base = r.equity_curve[0][1]
        series.append({"id": r.id, "name": r.name, "values": [round(100 * m[d] / base, 3) if d in m else None for d in labels]})
    keys = ["total_return", "cagr", "annualized_volatility", "sharpe_ratio", "sortino_ratio", "calmar_ratio", "max_drawdown",
            "win_rate", "profit_factor", "number_of_trades", "exposure", "turnover_annualized"]
    return {"labels": labels, "series": series,
            "table": [{"id": r.id, "name": r.name, "strategy": r.strategy_type, "symbols": r.symbols,
                       "period": f"{r.start_date} to {r.end_date}", **{k: (r.metrics or {}).get(k) for k in keys}} for r in runs],
            "note": "Runs may cover different periods/instruments; compare like with like."}


def latest_signals() -> list[dict]:
    """Current position each reference strategy would hold after the latest close (no orders are placed)."""
    rules = [("sma_crossover", {"fast": 50, "slow": 200}), ("momentum", {"lookback": 126}), ("rsi", {})]
    out = []
    for sym in ms.symbols_with_data(investable_only=True, min_obs=260):
        h = ms.history(sym, date.today() - timedelta(days=900))
        if len(h["close"]) < 260:
            continue
        data = {sym: {"close": h["close"], "open": h["open"], "high": h["high"], "low": h["low"], "has_ohlc": h["has_ohlc"]}}
        row = {"symbol": sym, "as_of": h["as_of"], "source": h["source"]}
        for key, params in rules:
            s = get_strategy(key)
            w = latest_signal(s, data, s.validate(params)).get(sym, 0.0)
            row[key] = "LONG" if w > 0 else "FLAT"
        out.append(row)
    return out
