"""Technical indicators (pure Python, causal).

Every function returns a list aligned with its input; positions inside the
warm-up window are ``None``.  The value at index *t* only uses observations at
indices <= *t*, which the backtester relies on to avoid look-ahead bias.
"""
from __future__ import annotations

import math
from typing import Sequence

from .mathx import TRADING_DAYS


def sma(values: Sequence[float], window: int) -> list:
    if window < 1:
        raise ValueError("window must be >= 1")
    out: list = [None] * len(values)
    acc = 0.0
    for i, v in enumerate(values):
        acc += v
        if i >= window:
            acc -= values[i - window]
        if i >= window - 1:
            out[i] = acc / window
    return out


def ema(values: Sequence[float], span: int) -> list:
    """Exponential moving average, alpha = 2/(span+1), seeded with the first SMA."""
    if span < 1:
        raise ValueError("span must be >= 1")
    out: list = [None] * len(values)
    if len(values) < span:
        return out
    alpha = 2.0 / (span + 1.0)
    prev = sum(values[:span]) / span
    out[span - 1] = prev
    for i in range(span, len(values)):
        prev = alpha * values[i] + (1.0 - alpha) * prev
        out[i] = prev
    return out


def _ema_sparse(values: Sequence, span: int) -> list:
    """EMA over a series that starts with ``None`` padding (used for the MACD signal)."""
    first = next((i for i, v in enumerate(values) if v is not None), None)
    out: list = [None] * len(values)
    if first is None:
        return out
    sub = ema([v for v in values[first:]], span)
    out[first:] = sub
    return out


def rsi(values: Sequence[float], period: int = 14) -> list:
    """Relative Strength Index with Wilder smoothing."""
    out: list = [None] * len(values)
    if len(values) <= period:
        return out
    gains = losses = 0.0
    for i in range(1, period + 1):
        ch = values[i] - values[i - 1]
        gains += max(ch, 0.0)
        losses += max(-ch, 0.0)
    avg_g, avg_l = gains / period, losses / period
    out[period] = 100.0 if avg_l == 0 else 100.0 - 100.0 / (1.0 + avg_g / avg_l)
    for i in range(period + 1, len(values)):
        ch = values[i] - values[i - 1]
        avg_g = (avg_g * (period - 1) + max(ch, 0.0)) / period
        avg_l = (avg_l * (period - 1) + max(-ch, 0.0)) / period
        out[i] = 100.0 if avg_l == 0 else 100.0 - 100.0 / (1.0 + avg_g / avg_l)
    return out


def macd(values: Sequence[float], fast: int = 12, slow: int = 26, signal: int = 9) -> dict:
    if fast >= slow:
        raise ValueError("fast period must be shorter than slow period")
    ef, es = ema(values, fast), ema(values, slow)
    line = [(a - b) if a is not None and b is not None else None for a, b in zip(ef, es)]
    sig = _ema_sparse(line, signal)
    hist = [(a - b) if a is not None and b is not None else None for a, b in zip(line, sig)]
    return {"macd": line, "signal": sig, "histogram": hist}


def bollinger(values: Sequence[float], window: int = 20, num_std: float = 2.0) -> dict:
    """Bollinger Bands (population standard deviation, as originally defined)."""
    mid = sma(values, window)
    upper: list = [None] * len(values)
    lower: list = [None] * len(values)
    pct_b: list = [None] * len(values)
    width: list = [None] * len(values)
    for i in range(window - 1, len(values)):
        win = values[i - window + 1: i + 1]
        m = mid[i]
        sd = math.sqrt(sum((x - m) ** 2 for x in win) / window)
        upper[i], lower[i] = m + num_std * sd, m - num_std * sd
        span = upper[i] - lower[i]
        pct_b[i] = (values[i] - lower[i]) / span if span > 0 else 0.5
        width[i] = span / m if m else None
    return {"middle": mid, "upper": upper, "lower": lower, "percent_b": pct_b, "bandwidth": width}


def true_range(high: Sequence[float], low: Sequence[float], close: Sequence[float]) -> list:
    out: list = [None] * len(close)
    for i in range(len(close)):
        if i == 0:
            out[i] = high[i] - low[i]
        else:
            pc = close[i - 1]
            out[i] = max(high[i] - low[i], abs(high[i] - pc), abs(low[i] - pc))
    return out


def atr(high: Sequence[float], low: Sequence[float], close: Sequence[float], period: int = 14) -> list:
    """Average True Range (Wilder).  Requires genuine high/low data."""
    tr = true_range(high, low, close)
    out: list = [None] * len(close)
    if len(close) <= period:
        return out
    prev = sum(tr[1: period + 1]) / period
    out[period] = prev
    for i in range(period + 1, len(close)):
        prev = (prev * (period - 1) + tr[i]) / period
        out[i] = prev
    return out


def historical_volatility(values: Sequence[float], window: int = 20,
                          periods_per_year: int = TRADING_DAYS) -> list:
    """Annualised rolling standard deviation of daily log returns."""
    out: list = [None] * len(values)
    rets = [None] + [math.log(values[i] / values[i - 1]) if values[i - 1] > 0 and values[i] > 0 else 0.0
                     for i in range(1, len(values))]
    for i in range(window, len(values)):
        win = rets[i - window + 1: i + 1]
        m = sum(win) / window
        var = sum((r - m) ** 2 for r in win) / (window - 1)
        out[i] = math.sqrt(var) * math.sqrt(periods_per_year)
    return out


def momentum(values: Sequence[float], window: int) -> list:
    out: list = [None] * len(values)
    for i in range(window, len(values)):
        base = values[i - window]
        out[i] = values[i] / base - 1.0 if base else None
    return out


def rate_of_change(values: Sequence[float], window: int) -> list:
    return [None if m is None else 100.0 * m for m in momentum(values, window)]


def rolling_zscore(values: Sequence[float], window: int) -> list:
    out: list = [None] * len(values)
    for i in range(window - 1, len(values)):
        win = values[i - window + 1: i + 1]
        m = sum(win) / window
        sd = math.sqrt(sum((x - m) ** 2 for x in win) / (window - 1)) if window > 1 else 0.0
        out[i] = (values[i] - m) / sd if sd > 0 else 0.0
    return out


def on_balance_volume(close: Sequence[float], volume: Sequence[float]) -> list:
    out: list = [None] * len(close)
    if not close:
        return out
    total = 0.0
    out[0] = 0.0
    for i in range(1, len(close)):
        if close[i] > close[i - 1]:
            total += volume[i]
        elif close[i] < close[i - 1]:
            total -= volume[i]
        out[i] = total
    return out


def volume_zscore(volume: Sequence[float], window: int = 20) -> list:
    """Z-score of today's volume versus the *previous* ``window`` sessions."""
    out: list = [None] * len(volume)
    for i in range(window, len(volume)):
        win = volume[i - window: i]
        m = sum(win) / window
        sd = math.sqrt(sum((x - m) ** 2 for x in win) / (window - 1))
        out[i] = (volume[i] - m) / sd if sd > 0 else 0.0
    return out


# Catalog used by the API / UI (name -> description, parameters, needs OHLCV?)
INDICATOR_CATALOG = {
    "sma": {"label": "Simple Moving Average", "params": {"window": 20}, "needs": "close"},
    "ema": {"label": "Exponential Moving Average", "params": {"span": 20}, "needs": "close"},
    "rsi": {"label": "Relative Strength Index", "params": {"period": 14}, "needs": "close"},
    "macd": {"label": "MACD (12, 26, 9)", "params": {"fast": 12, "slow": 26, "signal": 9}, "needs": "close"},
    "bollinger": {"label": "Bollinger Bands", "params": {"window": 20, "num_std": 2.0}, "needs": "close"},
    "atr": {"label": "Average True Range", "params": {"period": 14}, "needs": "ohlc"},
    "hist_vol": {"label": "Historical Volatility (annualised)", "params": {"window": 20}, "needs": "close"},
    "momentum": {"label": "Momentum (total return over window)", "params": {"window": 63}, "needs": "close"},
    "roc": {"label": "Rate of Change (%)", "params": {"window": 10}, "needs": "close"},
    "obv": {"label": "On-Balance Volume", "params": {}, "needs": "volume"},
    "volume_z": {"label": "Volume z-score vs prior 20 sessions", "params": {"window": 20}, "needs": "volume"},
}
