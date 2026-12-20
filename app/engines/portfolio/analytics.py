"""Portfolio accounting and analytics (average-cost positions, valuation, returns, allocation)."""
from __future__ import annotations

import math
from collections import defaultdict
from datetime import date, timedelta
from typing import Sequence

from ..quantitative.mathx import correlation_matrix, covariance_matrix, round_or_none


class PortfolioError(ValueError):
    pass


def positions_from_trades(trades: Sequence[dict]) -> dict:
    """Replay trades (sorted by date, then id) using the average-cost method.

    Each trade dict needs: asset_id, side (BUY/SELL), quantity, price, fees, trade_date.
    Fees on purchases are capitalised into the cost basis; fees on sales reduce realised P&L.
    """
    book: dict = {}
    for t in sorted(trades, key=lambda x: (x["trade_date"], x.get("id", 0))):
        a = t["asset_id"]
        p = book.setdefault(a, {"quantity": 0.0, "avg_cost": 0.0, "realized_pnl": 0.0,
                                "total_fees": 0.0, "first_trade_date": t["trade_date"]})
        qty, price, fees = float(t["quantity"]), float(t["price"]), float(t.get("fees") or 0.0)
        if qty <= 0 or price <= 0:
            raise PortfolioError("Trade quantity and price must be positive.")
        if t["side"] == "BUY":
            new_qty = p["quantity"] + qty
            p["avg_cost"] = (p["avg_cost"] * p["quantity"] + price * qty + fees) / new_qty
            p["quantity"] = new_qty
        elif t["side"] == "SELL":
            if qty > p["quantity"] + 1e-9:
                raise PortfolioError(f"Sell quantity {qty} exceeds the position held ({p['quantity']:.6f}).")
            p["realized_pnl"] += (price - p["avg_cost"]) * qty - fees
            p["quantity"] -= qty
            if p["quantity"] < 1e-9:
                p["quantity"] = 0.0
        else:
            raise PortfolioError(f"Unknown trade side '{t['side']}'.")
        p["total_fees"] += fees
    return book


def quantity_timeline(trades: Sequence[dict], dates: Sequence[date]) -> dict:
    """Quantity held at the END of each date for every asset (trades effective on trade_date)."""
    by_asset: dict = defaultdict(list)
    for t in trades:
        sign = 1.0 if t["side"] == "BUY" else -1.0
        by_asset[t["asset_id"]].append((t["trade_date"], sign * float(t["quantity"])))
    out = {}
    for a, evs in by_asset.items():
        evs.sort()
        q, j, series = 0.0, 0, []
        for d in dates:
            while j < len(evs) and evs[j][0] <= d:
                q += evs[j][1]
                j += 1
            series.append(max(q, 0.0))
        out[a] = series
    return out


def cash_timeline(trades: Sequence[dict], dates: Sequence[date], initial_cash: float) -> list[float]:
    evs = sorted((t["trade_date"], (-1 if t["side"] == "BUY" else 1) * float(t["quantity"]) * float(t["price"])
                  - float(t.get("fees") or 0.0)) for t in trades)
    cash, j, out = float(initial_cash), 0, []
    for d in dates:
        while j < len(evs) and evs[j][0] <= d:
            cash += evs[j][1]
            j += 1
        out.append(cash)
    return out


def forward_fill(dates: Sequence[date], series: dict) -> list:
    """Align a {date: price} mapping onto ``dates`` with forward fill (None before first value)."""
    out, last = [], None
    for d in dates:
        if d in series:
            last = series[d]
        out.append(last)
    return out


def valuation(dates: Sequence[date], prices: dict, qty: dict, cash: Sequence[float] | None = None) -> list[float]:
    vals = []
    for i in range(len(dates)):
        v = 0.0
        for a, q in qty.items():
            px = prices[a][i]
            if q[i] and px is not None:
                v += q[i] * px
        if cash is not None:
            v += cash[i]
        vals.append(v)
    return vals


def holdings_returns(dates: Sequence[date], prices: dict, qty: dict, cash: Sequence[float] | None = None) -> list[float]:
    """Time-weighted daily returns from the previous day's holdings (cash flows excluded)."""
    rets = []
    for i in range(1, len(dates)):
        v_prev, pnl = 0.0, 0.0
        for a, q in qty.items():
            p0, p1 = prices[a][i - 1], prices[a][i]
            if q[i - 1] and p0 is not None and p1 is not None:
                v_prev += q[i - 1] * p0
                pnl += q[i - 1] * (p1 - p0)
        if cash is not None:
            v_prev += cash[i - 1]
        rets.append(pnl / v_prev if v_prev > 0 else 0.0)
    return rets


def period_returns(dates: Sequence[date], index: Sequence[float]) -> dict:
    """Trailing returns from a value index aligned with ``dates`` (index[0] is the base)."""
    if len(index) < 2:
        return {}
    last_d, last_v = dates[-1], index[-1]

    def ret_since(target: date):
        for d, v in zip(reversed(dates), reversed(index)):
            if d <= target:
                return last_v / v - 1.0 if v else None
        return None

    def ret_bars(k: int):
        return last_v / index[-1 - k] - 1.0 if len(index) > k and index[-1 - k] else None

    return {
        "1D": round_or_none(ret_bars(1)), "1W": round_or_none(ret_since(last_d - timedelta(days=7))),
        "1M": round_or_none(ret_since(last_d - timedelta(days=30))),
        "3M": round_or_none(ret_since(last_d - timedelta(days=91))),
        "YTD": round_or_none(ret_since(date(last_d.year - 1, 12, 31))),
        "1Y": round_or_none(ret_since(last_d - timedelta(days=365))),
        "since_inception": round_or_none(last_v / index[0] - 1.0 if index[0] else None),
    }


def allocation(values: dict, meta: dict) -> dict:
    """Weights by asset, asset class, sector and currency. ``values``: asset_id -> market value."""
    total = sum(v for v in values.values() if v > 0)
    groups = {"asset": defaultdict(float), "asset_class": defaultdict(float),
              "sector": defaultdict(float), "currency": defaultdict(float)}
    for a, v in values.items():
        if v <= 0 or total <= 0:
            continue
        w = v / total
        m = meta.get(a, {})
        groups["asset"][m.get("symbol", str(a))] += w
        groups["asset_class"][m.get("asset_class") or "unclassified"] += w
        groups["sector"][m.get("sector") or "unclassified"] += w
        groups["currency"][m.get("currency") or "USD"] += w
    return {k: sorted(({"name": n, "weight": round(w, 6)} for n, w in g.items()), key=lambda x: -x["weight"])
            for k, g in groups.items()}


def concentration(weights: Sequence[float]) -> dict:
    ws = sorted((w for w in weights if w > 0), reverse=True)
    if not ws:
        return {"hhi": None, "effective_n": None, "top1": None, "top5": None}
    hhi = sum(w * w for w in ws)
    return {"hhi": round(hhi, 6), "effective_n": round(1.0 / hhi, 3), "top1": round(ws[0], 6),
            "top5": round(sum(ws[:5]), 6), "positions": len(ws)}


def diversification_ratio(weights: Sequence[float], cov: Sequence[Sequence[float]]) -> float | None:
    vols = [math.sqrt(max(cov[i][i], 0.0)) for i in range(len(weights))]
    port_var = sum(weights[i] * weights[j] * cov[i][j] for i in range(len(weights)) for j in range(len(weights)))
    if port_var <= 0:
        return None
    return sum(w * v for w, v in zip(weights, vols)) / math.sqrt(port_var)


def aligned_returns(dates: Sequence[date], prices: dict, lookback: int) -> tuple[list, dict]:
    """Daily simple returns for each asset over the last ``lookback`` bars where all assets have prices."""
    keys = list(prices)
    rows = [i for i in range(len(dates)) if all(prices[k][i] is not None for k in keys)]
    rows = rows[-(lookback + 1):]
    rets = {k: [] for k in keys}
    out_dates = []
    for a, b in zip(rows[:-1], rows[1:]):
        out_dates.append(dates[b])
        for k in keys:
            p0, p1 = prices[k][a], prices[k][b]
            rets[k].append(p1 / p0 - 1.0 if p0 else 0.0)
    return out_dates, rets


def correlation_table(rets: dict) -> dict:
    keys = [k for k in rets if len(rets[k]) > 2]
    if len(keys) < 2:
        return {"labels": keys, "matrix": []}
    m = correlation_matrix([rets[k] for k in keys])
    return {"labels": keys, "matrix": [[round(x, 4) for x in row] for row in m]}


def covariance_table(rets: dict, periods: int = 252) -> tuple[list, list]:
    keys = list(rets)
    cov = covariance_matrix([rets[k] for k in keys])
    return keys, [[c * periods for c in row] for row in cov]
