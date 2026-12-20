"""Leakage-safe feature engineering for market prediction tasks.

Features at row *t* use prices up to *t* only.  Targets look forward
(t+1 .. t+h) and are used exclusively as labels; the validation splitter
purges ``h`` rows between training and evaluation windows so overlapping
forward-looking labels cannot leak information.
"""
from __future__ import annotations

import math
from typing import Sequence

from ..quantitative import indicators as ind

PRICE_FEATURES = [
    "ret_1d", "ret_5d", "ret_21d", "vol_21d", "vol_63d", "rsi_14", "macd_hist_pct",
    "dist_sma50", "dist_sma200", "mom_126d", "drawdown_252d", "vol_ratio_21_63",
]
FEATURE_DESCRIPTIONS = {
    "ret_1d": "1-day simple return", "ret_5d": "5-day simple return", "ret_21d": "21-day simple return",
    "vol_21d": "21-day annualised volatility", "vol_63d": "63-day annualised volatility",
    "rsi_14": "14-day RSI", "macd_hist_pct": "MACD histogram / price",
    "dist_sma50": "Distance from 50-day SMA", "dist_sma200": "Distance from 200-day SMA",
    "mom_126d": "126-day momentum", "drawdown_252d": "Drawdown from 252-day high",
    "vol_ratio_21_63": "Short/long volatility ratio",
}
MIN_HISTORY = 253


def price_feature_rows(closes: Sequence[float]) -> list[dict]:
    """Return [{'index': i, 'x': [features...]}] for every index with complete features."""
    n = len(closes)
    if n < MIN_HISTORY + 10:
        return []
    vol21 = ind.historical_volatility(closes, 21)
    vol63 = ind.historical_volatility(closes, 63)
    rsi14 = ind.rsi(closes, 14)
    hist = ind.macd(closes)["histogram"]
    sma50, sma200 = ind.sma(closes, 50), ind.sma(closes, 200)
    rows = []
    for i in range(MIN_HISTORY - 1, n):
        if None in (vol21[i], vol63[i], rsi14[i], hist[i], sma50[i], sma200[i]):
            continue
        c = closes[i]
        high252 = max(closes[i - 251: i + 1])
        x = [
            c / closes[i - 1] - 1.0, c / closes[i - 5] - 1.0, c / closes[i - 21] - 1.0,
            vol21[i], vol63[i], rsi14[i] / 100.0, hist[i] / c,
            c / sma50[i] - 1.0, c / sma200[i] - 1.0, c / closes[i - 126] - 1.0,
            c / high252 - 1.0, vol21[i] / vol63[i] if vol63[i] else 1.0,
        ]
        if all(math.isfinite(v) for v in x):
            rows.append({"index": i, "x": x})
    return rows


def forward_return(closes: Sequence[float], i: int, h: int) -> float | None:
    return closes[i + h] / closes[i] - 1.0 if i + h < len(closes) else None


def forward_volatility(closes: Sequence[float], i: int, h: int) -> float | None:
    """Annualised realised volatility of log returns over (t+1 .. t+h)."""
    if i + h >= len(closes) or h < 2:
        return None
    rets = [math.log(closes[k] / closes[k - 1]) for k in range(i + 1, i + h + 1)]
    m = sum(rets) / len(rets)
    return math.sqrt(sum((r - m) ** 2 for r in rets) / (len(rets) - 1)) * math.sqrt(252)


def har_features(closes: Sequence[float]) -> list[dict]:
    """HAR-RV inputs: daily |r| (annualised), 5-day and 22-day realised vol, at each index."""
    n = len(closes)
    lr = [0.0] + [math.log(closes[k] / closes[k - 1]) for k in range(1, n)]
    rows = []
    for i in range(23, n):
        rv_d = abs(lr[i]) * math.sqrt(252)
        w5 = lr[i - 4: i + 1]
        w22 = lr[i - 21: i + 1]
        rv_w = math.sqrt(sum(r * r for r in w5) / 5) * math.sqrt(252)
        rv_m = math.sqrt(sum(r * r for r in w22) / 22) * math.sqrt(252)
        rows.append({"index": i, "x": [rv_d, rv_w, rv_m]})
    return rows


def regime_rows(closes: Sequence[float], window: int = 21) -> list[dict]:
    """Rolling (annualised return, annualised volatility) pairs for regime clustering."""
    vol = ind.historical_volatility(closes, window)
    rows = []
    for i in range(window, len(closes)):
        if vol[i] is None:
            continue
        ret = (closes[i] / closes[i - window]) ** (252.0 / window) - 1.0
        rows.append({"index": i, "x": [max(min(ret, 5.0), -0.99), vol[i]]})
    return rows
