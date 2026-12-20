"""Quantitative trading strategies.

Each strategy converts market data into *target portfolio weights*.  The
weight produced for bar ``i`` may only use data up to and including bar
``i``; the engine executes it on bar ``i + 1``.  Strategies are long-only
(weights in [0, 1]) - shorting, leverage and borrow costs are out of scope.
"""
from __future__ import annotations

import math
from typing import Sequence

from ..quantitative import indicators as ind
from ..quantitative.mathx import mean, stdev


class ParamError(ValueError):
    pass


class BaseStrategy:
    key = ""
    label = ""
    description = ""
    multi_asset = False
    params_spec: dict = {}

    def validate(self, params: dict | None) -> dict:
        params = dict(params or {})
        clean = {}
        for name, spec in self.params_spec.items():
            raw = params.get(name, spec["default"])
            try:
                val = spec["type"](raw) if spec["type"] is not bool else (
                    raw if isinstance(raw, bool) else str(raw).lower() in {"1", "true", "yes", "on"})
            except (TypeError, ValueError):
                raise ParamError(f"Parameter '{name}' must be of type {spec['type'].__name__}")
            if "min" in spec and val < spec["min"]:
                raise ParamError(f"Parameter '{name}' must be >= {spec['min']}")
            if "max" in spec and val > spec["max"]:
                raise ParamError(f"Parameter '{name}' must be <= {spec['max']}")
            clean[name] = val
        self.check(clean)
        return clean

    def check(self, p: dict) -> None:  # cross-parameter validation hook
        return None

    def warmup(self, p: dict) -> int:
        return 1

    def target_weights(self, data: dict, p: dict) -> list[dict]:
        raise NotImplementedError

    def describe(self) -> dict:
        return {
            "key": self.key, "label": self.label, "description": self.description,
            "multi_asset": self.multi_asset,
            "params": {k: {kk: (vv.__name__ if kk == "type" else vv) for kk, vv in v.items()}
                       for k, v in self.params_spec.items()},
        }


def _single(data: dict) -> tuple[str, list[float]]:
    sym = next(iter(data))
    return sym, data[sym]["close"]


class BuyAndHold(BaseStrategy):
    key, label = "buy_and_hold", "Buy and hold"
    description = "Invest fully on the first bar and hold. Used as the passive benchmark."
    params_spec = {}

    def target_weights(self, data, p):
        sym, close = _single(data)
        return [{sym: 1.0} for _ in close]


class SmaCrossover(BaseStrategy):
    key, label = "sma_crossover", "Moving-average crossover"
    description = "Long when the fast SMA is above the slow SMA, flat otherwise (trend following)."
    params_spec = {
        "fast": {"type": int, "default": 50, "min": 2, "max": 250, "help": "Fast SMA window (bars)"},
        "slow": {"type": int, "default": 200, "min": 5, "max": 400, "help": "Slow SMA window (bars)"},
    }

    def check(self, p):
        if p["fast"] >= p["slow"]:
            raise ParamError("'fast' must be smaller than 'slow'")

    def warmup(self, p):
        return p["slow"]

    def target_weights(self, data, p):
        sym, close = _single(data)
        f, s = ind.sma(close, p["fast"]), ind.sma(close, p["slow"])
        return [{sym: 1.0 if (a is not None and b is not None and a > b) else 0.0} for a, b in zip(f, s)]


class Momentum(BaseStrategy):
    key, label = "momentum", "Time-series momentum"
    description = ("Long when the trailing return over 'lookback' bars (skipping the most recent "
                   "'skip' bars to avoid short-term reversal) exceeds 'threshold'.")
    params_spec = {
        "lookback": {"type": int, "default": 126, "min": 5, "max": 504, "help": "Formation period (bars)"},
        "skip": {"type": int, "default": 0, "min": 0, "max": 63, "help": "Most recent bars excluded"},
        "threshold": {"type": float, "default": 0.0, "min": -0.5, "max": 0.5, "help": "Minimum return to go long"},
    }

    def warmup(self, p):
        return p["lookback"] + p["skip"]

    def target_weights(self, data, p):
        sym, close = _single(data)
        out = []
        for i in range(len(close)):
            j, k = i - p["skip"], i - p["skip"] - p["lookback"]
            if k < 0:
                out.append({sym: 0.0})
                continue
            mom = close[j] / close[k] - 1.0
            out.append({sym: 1.0 if mom > p["threshold"] else 0.0})
        return out


class MeanReversion(BaseStrategy):
    key, label = "mean_reversion", "Mean reversion (z-score)"
    description = ("Buy when price falls 'entry_z' standard deviations below its rolling mean; "
                   "exit once the z-score recovers above 'exit_z'.")
    params_spec = {
        "window": {"type": int, "default": 20, "min": 5, "max": 250, "help": "Rolling window (bars)"},
        "entry_z": {"type": float, "default": 1.5, "min": 0.25, "max": 5.0, "help": "Entry threshold (std devs below mean)"},
        "exit_z": {"type": float, "default": 0.0, "min": -3.0, "max": 3.0, "help": "Exit when z rises above this"},
    }

    def warmup(self, p):
        return p["window"]

    def target_weights(self, data, p):
        sym, close = _single(data)
        z = ind.rolling_zscore(close, p["window"])
        out, holding = [], False
        for zi in z:
            if zi is not None:
                if not holding and zi < -p["entry_z"]:
                    holding = True
                elif holding and zi > p["exit_z"]:
                    holding = False
            out.append({sym: 1.0 if holding else 0.0})
        return out


class RsiStrategy(BaseStrategy):
    key, label = "rsi", "RSI oversold / overbought"
    description = "Buy when RSI drops below 'oversold'; sell when RSI rises above 'overbought'."
    params_spec = {
        "period": {"type": int, "default": 14, "min": 2, "max": 100, "help": "RSI period"},
        "oversold": {"type": float, "default": 30.0, "min": 1.0, "max": 50.0, "help": "Entry level"},
        "overbought": {"type": float, "default": 70.0, "min": 50.0, "max": 99.0, "help": "Exit level"},
    }

    def warmup(self, p):
        return p["period"] + 1

    def target_weights(self, data, p):
        sym, close = _single(data)
        r = ind.rsi(close, p["period"])
        out, holding = [], False
        for ri in r:
            if ri is not None:
                if not holding and ri < p["oversold"]:
                    holding = True
                elif holding and ri > p["overbought"]:
                    holding = False
            out.append({sym: 1.0 if holding else 0.0})
        return out


class BollingerStrategy(BaseStrategy):
    key, label = "bollinger", "Bollinger Band reversion"
    description = "Buy when the close falls below the lower band; exit when it crosses back above the middle band."
    params_spec = {
        "window": {"type": int, "default": 20, "min": 5, "max": 250, "help": "Band window (bars)"},
        "num_std": {"type": float, "default": 2.0, "min": 0.5, "max": 4.0, "help": "Band width (std devs)"},
    }

    def warmup(self, p):
        return p["window"]

    def target_weights(self, data, p):
        sym, close = _single(data)
        bb = ind.bollinger(close, p["window"], p["num_std"])
        out, holding = [], False
        for c, lo, mid in zip(close, bb["lower"], bb["middle"]):
            if lo is not None:
                if not holding and c < lo:
                    holding = True
                elif holding and c > mid:
                    holding = False
            out.append({sym: 1.0 if holding else 0.0})
        return out


class VolatilityTargetTrend(BaseStrategy):
    key, label = "volatility_target", "Volatility-adjusted trend"
    description = ("Long when price is above its trend SMA; position size = target volatility / "
                   "realised volatility, capped at 'max_weight' (no leverage by default).")
    params_spec = {
        "trend_window": {"type": int, "default": 100, "min": 10, "max": 400, "help": "Trend SMA window"},
        "vol_window": {"type": int, "default": 20, "min": 5, "max": 252, "help": "Realised volatility window"},
        "target_vol": {"type": float, "default": 0.15, "min": 0.02, "max": 1.0, "help": "Annualised volatility target"},
        "max_weight": {"type": float, "default": 1.0, "min": 0.1, "max": 1.0, "help": "Maximum portfolio weight"},
    }

    def warmup(self, p):
        return max(p["trend_window"], p["vol_window"] + 1)

    def target_weights(self, data, p):
        sym, close = _single(data)
        trend = ind.sma(close, p["trend_window"])
        vol = ind.historical_volatility(close, p["vol_window"])
        out = []
        for c, t, v in zip(close, trend, vol):
            if t is None or v is None or v <= 0 or c <= t:
                out.append({sym: 0.0})
            else:
                out.append({sym: min(p["max_weight"], p["target_vol"] / v)})
        return out


class MultiFactor(BaseStrategy):
    key, label = "multi_factor", "Multi-factor rotation"
    multi_asset = True
    description = ("Cross-sectional ranking on momentum (+), volatility (-) and trend filter. Every "
                   "'rebalance_days' bars hold the 'top_n' best-scoring assets in equal weight.")
    params_spec = {
        "momentum_window": {"type": int, "default": 126, "min": 10, "max": 504, "help": "Momentum lookback"},
        "vol_window": {"type": int, "default": 63, "min": 10, "max": 252, "help": "Volatility lookback"},
        "trend_window": {"type": int, "default": 200, "min": 10, "max": 400, "help": "Trend filter SMA"},
        "vol_weight": {"type": float, "default": 0.5, "min": 0.0, "max": 2.0, "help": "Weight on low-volatility factor"},
        "top_n": {"type": int, "default": 2, "min": 1, "max": 20, "help": "Number of assets held"},
        "rebalance_days": {"type": int, "default": 21, "min": 1, "max": 126, "help": "Bars between rebalances"},
        "require_trend": {"type": bool, "default": True, "help": "Only hold assets above their trend SMA"},
    }

    def warmup(self, p):
        return max(p["momentum_window"], p["vol_window"] + 1, p["trend_window"])

    def target_weights(self, data, p):
        syms = list(data)
        n = len(next(iter(data.values()))["close"])
        mom = {s: ind.momentum(data[s]["close"], p["momentum_window"]) for s in syms}
        vol = {s: ind.historical_volatility(data[s]["close"], p["vol_window"]) for s in syms}
        trend = {s: ind.sma(data[s]["close"], p["trend_window"]) for s in syms}
        out: list[dict] = []
        current = {s: 0.0 for s in syms}
        start = self.warmup(p)
        for i in range(n):
            if i >= start and (i - start) % p["rebalance_days"] == 0:
                cands = [s for s in syms if mom[s][i] is not None and vol[s][i] is not None and trend[s][i] is not None]
                if p["require_trend"]:
                    cands = [s for s in cands if data[s]["close"][i] > trend[s][i]]
                current = {s: 0.0 for s in syms}
                if cands:
                    m_vals = [mom[s][i] for s in cands]
                    v_vals = [vol[s][i] for s in cands]
                    m_mu, v_mu = mean(m_vals), mean(v_vals)
                    m_sd = stdev(m_vals) if len(cands) > 1 else 0.0
                    v_sd = stdev(v_vals) if len(cands) > 1 else 0.0
                    scores = {}
                    for s in cands:
                        zm = (mom[s][i] - m_mu) / m_sd if m_sd > 0 else 0.0
                        zv = (vol[s][i] - v_mu) / v_sd if v_sd > 0 else 0.0
                        scores[s] = zm - p["vol_weight"] * zv
                    chosen = sorted(cands, key=lambda s: scores[s], reverse=True)[: p["top_n"]]
                    for s in chosen:
                        current[s] = 1.0 / len(chosen)
            out.append(dict(current))
        return out


STRATEGIES: dict[str, BaseStrategy] = {
    s.key: s for s in (
        SmaCrossover(), Momentum(), MeanReversion(), RsiStrategy(), BollingerStrategy(),
        VolatilityTargetTrend(), MultiFactor(), BuyAndHold(),
    )
}


def get_strategy(key: str) -> BaseStrategy:
    try:
        return STRATEGIES[key]
    except KeyError:
        raise ParamError(f"Unknown strategy '{key}'. Available: {', '.join(STRATEGIES)}")


def strategy_catalog() -> list[dict]:
    return [s.describe() for s in STRATEGIES.values()]


def latest_signal(strategy: BaseStrategy, data: dict, params: dict) -> dict:
    """Return the most recent target weights (what the strategy would hold after today's close)."""
    w = strategy.target_weights(data, params)
    return w[-1] if w else {}


def is_finite_series(xs: Sequence[float]) -> bool:
    return all(x is not None and math.isfinite(x) and x > 0 for x in xs)
