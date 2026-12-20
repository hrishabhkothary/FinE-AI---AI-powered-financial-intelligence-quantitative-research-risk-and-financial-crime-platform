"""Event-driven daily backtesting engine (pure Python).

Timeline per bar ``i``:
  1. Orders decided at the close of bar ``i-1`` are filled at bar ``i``'s OPEN
     (or CLOSE when the data set has no open/high/low), including slippage and
     commission.  Order sizes use the close of ``i-1`` (information available
     at decision time).
  2. Stop-loss / take-profit levels are checked against bar ``i``'s low/high
     (close-only data: against the close).  If both are touched in one bar the
     stop is assumed to fill first (conservative).
  3. The portfolio is marked to market at bar ``i``'s close.
  4. The strategy computes new target weights from data up to bar ``i``.

Long-only, no leverage, fractional quantities allowed, cash never negative.
"""
from __future__ import annotations

import time
from dataclasses import asdict, dataclass
from datetime import date
from typing import Sequence

from ..quantitative.mathx import drawdown_series, round_or_none
from .metrics import performance_metrics, relative_metrics
from .strategies import BaseStrategy

MIN_BARS = 30


class BacktestError(ValueError):
    pass


@dataclass
class BacktestConfig:
    initial_capital: float = 100_000.0
    commission_bps: float = 5.0
    slippage_bps: float = 5.0
    stop_loss_pct: float | None = None
    take_profit_pct: float | None = None
    min_trade_weight: float = 0.01
    risk_free_annual: float = 0.0

    def validate(self) -> None:
        if not 100 <= self.initial_capital <= 1e10:
            raise BacktestError("initial_capital must be between 100 and 10,000,000,000")
        if not 0 <= self.commission_bps <= 500 or not 0 <= self.slippage_bps <= 500:
            raise BacktestError("commission_bps and slippage_bps must be between 0 and 500")
        for name in ("stop_loss_pct", "take_profit_pct"):
            v = getattr(self, name)
            if v is not None and not 0.001 <= v <= 0.95:
                raise BacktestError(f"{name} must be between 0.001 and 0.95 (fraction, e.g. 0.08 = 8%)")
        if not 0 <= self.min_trade_weight <= 0.5:
            raise BacktestError("min_trade_weight must be between 0 and 0.5")


class _Position:
    __slots__ = ("qty", "avg_price", "entry_date", "entry_index", "fees", "realized", "cost_in", "qty_in")

    def __init__(self):
        self.qty = 0.0
        self.avg_price = 0.0
        self.entry_date = None
        self.entry_index = None
        self.fees = 0.0
        self.realized = 0.0
        self.cost_in = 0.0
        self.qty_in = 0.0


def run_backtest(bars: dict[str, dict], dates: Sequence[date], strategy: BaseStrategy, params: dict,
                 config: BacktestConfig, benchmark_close: Sequence[float] | None = None) -> dict:
    """Run ``strategy`` over aligned ``bars`` and return equity curve, trades and statistics.

    ``bars[symbol]`` holds equal-length lists ``open/high/low/close`` aligned with
    ``dates`` plus ``has_ohlc`` (False for close-only series).
    """
    started = time.perf_counter()
    config.validate()
    n = len(dates)
    if n < MIN_BARS:
        raise BacktestError(f"At least {MIN_BARS} aligned observations are required (got {n}).")
    syms = list(bars)
    if not syms:
        raise BacktestError("No instruments supplied.")
    if not strategy.multi_asset and len(syms) != 1:
        raise BacktestError(f"Strategy '{strategy.key}' trades a single instrument; choose exactly one symbol.")
    if strategy.multi_asset and len(syms) < 2:
        raise BacktestError("The multi-factor strategy needs at least two instruments.")
    for s in syms:
        if len(bars[s]["close"]) != n:
            raise BacktestError(f"Price series for {s} is not aligned with the calendar.")
        if any((c is None or c <= 0) for c in bars[s]["close"]):
            raise BacktestError(f"Price series for {s} contains missing or non-positive closes.")

    warm = strategy.warmup(params)
    warnings: list[str] = []
    if warm >= n - 5:
        raise BacktestError(f"Not enough history: strategy warm-up needs {warm} bars but only {n} are available.")

    targets = strategy.target_weights(bars, params)
    comm = config.commission_bps / 1e4
    slip = config.slippage_bps / 1e4
    cash = float(config.initial_capital)
    pos = {s: _Position() for s in syms}
    stopped = {s: False for s in syms}
    equity_curve: list[float] = []
    exposures: list[float] = []
    trades: list[dict] = []
    traded_notional = 0.0
    all_ohlc = all(bars[s].get("has_ohlc", False) for s in syms)
    if not all_ohlc:
        warnings.append("At least one series has close prices only: orders fill at the next close and "
                        "stop/target levels are evaluated on closing prices (intrabar moves are not visible).")

    def close_trade(s: str, i: int, price: float, reason: str) -> None:
        p = pos[s]
        cost_basis = p.cost_in if p.cost_in > 0 else p.avg_price * p.qty
        pnl = p.realized
        trades.append({
            "symbol": s, "side": "LONG",
            "entry_date": p.entry_date.isoformat(), "entry_price": round_or_none(p.avg_price, 6),
            "exit_date": dates[i].isoformat(), "exit_price": round_or_none(price, 6),
            "quantity": round_or_none(p.qty_in, 6),
            "pnl": round_or_none(pnl, 2), "return_pct": round_or_none(pnl / cost_basis if cost_basis else None),
            "fees": round_or_none(p.fees, 2), "exit_reason": reason, "bars_held": i - p.entry_index,
        })
        pos[s] = _Position()

    def sell(s: str, i: int, qty: float, base_px: float, reason: str) -> None:
        nonlocal cash, traded_notional
        p = pos[s]
        qty = min(qty, p.qty)
        if qty <= 0:
            return
        px = base_px * (1.0 - slip)
        proceeds = px * qty
        fee = proceeds * comm
        cash += proceeds - fee
        traded_notional += proceeds
        p.realized += (px - p.avg_price) * qty - fee
        p.fees += fee
        p.qty -= qty
        if p.qty <= 1e-12:
            close_trade(s, i, px, reason)

    def buy(s: str, i: int, qty: float, base_px: float) -> None:
        nonlocal cash, traded_notional
        px = base_px * (1.0 + slip)
        max_qty = cash / (px * (1.0 + comm)) if px > 0 else 0.0
        qty = min(qty, max_qty)
        if qty <= 1e-12:
            return
        cost = px * qty
        fee = cost * comm
        cash -= cost + fee
        traded_notional += cost
        p = pos[s]
        if p.qty <= 1e-12:
            p.entry_date, p.entry_index = dates[i], i
        p.avg_price = (p.avg_price * p.qty + px * qty) / (p.qty + qty)
        p.qty += qty
        p.qty_in += qty
        p.cost_in += cost
        p.fees += fee
        p.realized -= fee

    for i in range(n):
        if i > 0:
            decided = targets[i - 1]
            for s in syms:  # a stopped-out symbol may re-enter only after its signal resets to flat
                if decided.get(s, 0.0) <= 0:
                    stopped[s] = False
            eq_prev = cash + sum(pos[s].qty * bars[s]["close"][i - 1] for s in syms)
            orders = []
            for s in syms:
                w = 0.0 if stopped[s] else max(0.0, float(decided.get(s, 0.0)))
                ref = bars[s]["close"][i - 1]
                desired = w * eq_prev / ref
                delta = desired - pos[s].qty
                full_exit = desired <= 1e-12 < pos[s].qty
                if abs(delta) * ref < config.min_trade_weight * eq_prev and not full_exit:
                    continue
                orders.append((s, delta, full_exit))
            exec_px = {s: (bars[s]["open"][i] if bars[s].get("has_ohlc") else bars[s]["close"][i]) for s in syms}
            for s, delta, full_exit in orders:  # sells first to release cash
                if delta < 0:
                    sell(s, i, pos[s].qty if full_exit else -delta, exec_px[s], "signal")
            for s, delta, _ in orders:
                if delta > 0:
                    buy(s, i, delta, exec_px[s])
            if config.stop_loss_pct or config.take_profit_pct:
                for s in syms:
                    p = pos[s]
                    if p.qty <= 1e-12:
                        continue
                    sl = p.avg_price * (1 - config.stop_loss_pct) if config.stop_loss_pct else None
                    tp = p.avg_price * (1 + config.take_profit_pct) if config.take_profit_pct else None
                    if bars[s].get("has_ohlc"):
                        o, h, lo = bars[s]["open"][i], bars[s]["high"][i], bars[s]["low"][i]
                        if sl is not None and lo <= sl:
                            sell(s, i, p.qty, o if o <= sl else sl, "stop_loss")
                            stopped[s] = True
                        elif tp is not None and h >= tp:
                            sell(s, i, p.qty, o if o >= tp else tp, "take_profit")
                            stopped[s] = True
                    else:
                        c = bars[s]["close"][i]
                        if sl is not None and c <= sl:
                            sell(s, i, p.qty, c, "stop_loss")
                            stopped[s] = True
                        elif tp is not None and c >= tp:
                            sell(s, i, p.qty, c, "take_profit")
                            stopped[s] = True
        pos_val = sum(pos[s].qty * bars[s]["close"][i] for s in syms)
        equity = cash + pos_val
        equity_curve.append(equity)
        exposures.append(pos_val / equity if equity > 0 else 0.0)

    open_trades = []
    for s in syms:  # report open positions (marked at the final close, no liquidation cost)
        p = pos[s]
        if p.qty > 1e-12:
            last = bars[s]["close"][-1]
            unreal = p.realized + (last - p.avg_price) * p.qty
            open_trades.append({
                "symbol": s, "side": "LONG", "entry_date": p.entry_date.isoformat(),
                "entry_price": round_or_none(p.avg_price, 6), "exit_date": None, "exit_price": round_or_none(last, 6),
                "quantity": round_or_none(p.qty, 6), "pnl": None, "unrealized_pnl": round_or_none(unreal, 2),
                "return_pct": round_or_none(unreal / p.cost_in if p.cost_in else None), "fees": round_or_none(p.fees, 2),
                "exit_reason": "open_at_end", "bars_held": n - 1 - p.entry_index,
            })

    if benchmark_close is not None and len(benchmark_close) == n and all(b and b > 0 for b in benchmark_close):
        bench_eq = [config.initial_capital * b / benchmark_close[0] for b in benchmark_close]
        bench_label = "benchmark"
    else:
        first = syms[0]
        bench_eq = [config.initial_capital * c / bars[first]["close"][0] for c in bars[first]["close"]]
        bench_label = f"buy-and-hold {first}"
    metrics = performance_metrics(dates, equity_curve, trades, exposures, traded_notional, config.risk_free_annual)
    bench_metrics = performance_metrics(dates, bench_eq, [], [1.0] * n, 0.0, config.risk_free_annual)
    relative = relative_metrics(equity_curve, bench_eq, config.risk_free_annual)
    if metrics["number_of_trades"] < 10:
        warnings.append(f"Only {metrics['number_of_trades']} closed trades: trade statistics (win rate, "
                        "profit factor) are not statistically reliable.")
    dd = drawdown_series(equity_curve)
    assumptions = [
        "Signals use information up to each bar's close and are executed on the next bar "
        + ("at the open." if all_ohlc else "(next open where available, otherwise next close)."),
        f"Costs: {config.commission_bps:g} bps commission and {config.slippage_bps:g} bps slippage per side.",
        "Long-only, no leverage, no short selling, fractional quantities allowed, uninvested cash earns 0%.",
        "Order size is computed from the previous close; buys are scaled down if cash is insufficient.",
        "Stops/targets: if a bar touches both levels the stop is assumed to fill first (conservative).",
        "Prices are provider-adjusted where the provider supplies adjustments; corporate-action handling "
        "is therefore inherited from the data source.",
        "The tested universe is chosen with present-day knowledge, so results contain survivorship bias.",
        "Market impact, borrow costs, taxes and financing are not modelled.",
    ]
    return {
        "dates": [d.isoformat() for d in dates],
        "equity": [round(v, 2) for v in equity_curve],
        "benchmark_equity": [round(v, 2) for v in bench_eq],
        "benchmark_label": bench_label,
        "drawdown": [round(v, 6) for v in dd],
        "exposure": [round(v, 4) for v in exposures],
        "trades": trades,
        "open_trades": open_trades,
        "metrics": metrics,
        "benchmark_metrics": bench_metrics,
        "relative": relative,
        "assumptions": assumptions,
        "warnings": warnings,
        "warmup_bars": warm,
        "config": asdict(config),
        "runtime_ms": int((time.perf_counter() - started) * 1000),
    }
