"""Performance and risk-adjusted return statistics for equity curves and trade lists."""
from __future__ import annotations

import math
from datetime import date
from typing import Sequence

from ..quantitative.mathx import (
    TRADING_DAYS, cagr, correlation, covariance, downside_deviation, excess_kurtosis,
    max_drawdown, mean, pct_change, round_or_none, skewness, stdev, variance,
)


def daily_rf(risk_free_annual: float, periods: int = TRADING_DAYS) -> float:
    return (1.0 + risk_free_annual) ** (1.0 / periods) - 1.0


def performance_metrics(dates: Sequence[date], equity: Sequence[float], trades: Sequence[dict] | None = None,
                        exposures: Sequence[float] | None = None, traded_notional: float = 0.0,
                        risk_free_annual: float = 0.0, periods: int = TRADING_DAYS) -> dict:
    """Compute return, risk and trade statistics for an equity curve."""
    trades = trades or []
    rets = pct_change(list(equity))
    days = (dates[-1] - dates[0]).days if len(dates) > 1 else 0
    years = days / 365.25 if days else 0.0
    rf_d = daily_rf(risk_free_annual, periods)
    excess = [r - rf_d for r in rets]
    vol = stdev(rets) * math.sqrt(periods) if len(rets) > 1 else 0.0
    sd_excess = stdev(excess) if len(excess) > 1 else 0.0
    sharpe = (mean(excess) / sd_excess * math.sqrt(periods)) if sd_excess > 1e-12 else None  # undefined, not infinite
    dd_dev = downside_deviation(rets, rf_d)
    sortino = (mean(excess) / dd_dev * math.sqrt(periods)) if dd_dev > 1e-12 and excess else None
    mdd = max_drawdown(list(equity))
    growth = cagr(equity[0], equity[-1], days) if days else None
    calmar = (growth / abs(mdd["max_drawdown"])) if growth is not None and mdd["max_drawdown"] < 0 else None

    closed = [t for t in trades if t.get("pnl") is not None]
    wins = [t["pnl"] for t in closed if t["pnl"] > 0]
    losses = [t["pnl"] for t in closed if t["pnl"] < 0]
    gross_win, gross_loss = math.fsum(wins), math.fsum(losses)
    avg_equity = mean(equity) if equity else 0.0

    return {
        "start_date": dates[0].isoformat() if dates else None,
        "end_date": dates[-1].isoformat() if dates else None,
        "observations": len(equity),
        "initial_equity": round_or_none(equity[0], 2) if equity else None,
        "final_equity": round_or_none(equity[-1], 2) if equity else None,
        "total_return": round_or_none(equity[-1] / equity[0] - 1.0) if equity else None,
        "cagr": round_or_none(growth),
        "annualized_return": round_or_none(mean(rets) * periods) if rets else None,
        "annualized_volatility": round_or_none(vol),
        "sharpe_ratio": round_or_none(sharpe, 4),
        "sortino_ratio": round_or_none(sortino, 4),
        "calmar_ratio": round_or_none(calmar, 4),
        "max_drawdown": round_or_none(mdd["max_drawdown"]),
        "max_drawdown_duration_bars": mdd["duration_bars"],
        "downside_deviation_annualized": round_or_none(dd_dev * math.sqrt(periods)),
        "best_day": round_or_none(max(rets)) if rets else None,
        "worst_day": round_or_none(min(rets)) if rets else None,
        "skewness": round_or_none(skewness(rets), 4) if rets else None,
        "excess_kurtosis": round_or_none(excess_kurtosis(rets), 4) if rets else None,
        "number_of_trades": len(closed),
        "win_rate": round_or_none(len(wins) / len(closed), 4) if closed else None,
        "profit_factor": round_or_none(gross_win / abs(gross_loss), 4) if gross_loss < 0 else None,
        "average_win": round_or_none(mean(wins), 2) if wins else None,
        "average_loss": round_or_none(mean(losses), 2) if losses else None,
        "average_trade_return": round_or_none(mean([t["return_pct"] for t in closed if t.get("return_pct") is not None]))
        if closed else None,
        "average_bars_held": round_or_none(mean([t.get("bars_held") or 0 for t in closed]), 1) if closed else None,
        "exposure": round_or_none(mean(exposures), 4) if exposures else None,
        "time_in_market": round_or_none(sum(1 for e in exposures if e > 1e-9) / len(exposures), 4) if exposures else None,
        "turnover_annualized": round_or_none(traded_notional / avg_equity / years, 4) if avg_equity and years else None,
        "risk_free_rate_annual": risk_free_annual,
    }


def relative_metrics(strategy_equity: Sequence[float], benchmark_equity: Sequence[float],
                     risk_free_annual: float = 0.0, periods: int = TRADING_DAYS) -> dict:
    """Beta, Jensen's alpha, correlation, tracking error and information ratio vs a benchmark."""
    rs, rb = pct_change(list(strategy_equity)), pct_change(list(benchmark_equity))
    if len(rs) < 20 or len(rs) != len(rb):
        return {}
    rf_d = daily_rf(risk_free_annual, periods)
    var_b = variance(rb)
    beta = covariance(rs, rb) / var_b if var_b > 0 else None
    alpha = None
    if beta is not None:
        alpha = (mean(rs) - rf_d - beta * (mean(rb) - rf_d)) * periods
    active = [a - b for a, b in zip(rs, rb)]
    te = stdev(active) * math.sqrt(periods) if len(active) > 1 else None
    ir = (mean(active) * periods / te) if te else None
    up = [(a, b) for a, b in zip(rs, rb) if b > 0]
    down = [(a, b) for a, b in zip(rs, rb) if b < 0]
    up_cap = (mean([a for a, _ in up]) / mean([b for _, b in up])) if up else None
    down_cap = (mean([a for a, _ in down]) / mean([b for _, b in down])) if down else None
    return {
        "beta": round_or_none(beta, 4),
        "alpha_annualized": round_or_none(alpha),
        "correlation": round_or_none(correlation(rs, rb), 4),
        "tracking_error": round_or_none(te),
        "information_ratio": round_or_none(ir, 4),
        "excess_total_return": round_or_none((strategy_equity[-1] / strategy_equity[0]) -
                                             (benchmark_equity[-1] / benchmark_equity[0])),
        "up_capture": round_or_none(up_cap, 4),
        "down_capture": round_or_none(down_cap, 4),
    }
