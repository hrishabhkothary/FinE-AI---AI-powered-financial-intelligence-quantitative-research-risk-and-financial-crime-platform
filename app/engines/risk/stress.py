"""Scenario-based stress testing of a portfolio.

Positions are dicts: symbol, value, asset_class, sector, beta (vs the market
proxy), duration_years, fx_exposure, rate_beta (empirical sensitivity of daily
returns to a 1.00 change in the 10Y yield, in decimal), returns (aligned daily
history for historical scenarios).  Shocks are instantaneous; results are
first-order approximations and never a prediction of losses.
"""
from __future__ import annotations

import math

from ..quantitative.mathx import norm_ppf, round_or_none

SCENARIO_LIBRARY = [
    {"key": "equity_down_10", "type": "market_decline", "label": "Equity market correction (-10%)", "shock_pct": -0.10},
    {"key": "equity_down_20", "type": "market_decline", "label": "Equity bear market (-20%)", "shock_pct": -0.20},
    {"key": "equity_down_35", "type": "market_decline", "label": "Severe equity crash (-35%)", "shock_pct": -0.35},
    {"key": "vol_shock_2x", "type": "volatility_shock", "label": "Volatility doubles, correlations rise", "multiplier": 2.0,
     "correlation_floor": 0.6},
    {"key": "rates_up_200", "type": "rate_shock", "label": "Interest rates +200 bp (parallel)", "bps": 200},
    {"key": "rates_down_100", "type": "rate_shock", "label": "Interest rates -100 bp (parallel)", "bps": -100},
    {"key": "usd_up_10", "type": "fx_shock", "label": "US dollar strengthens 10%", "usd_move_pct": 0.10},
    {"key": "tech_down_25", "type": "sector_shock", "label": "Technology sector -25%", "sector": "Technology", "shock_pct": -0.25},
    {"key": "crypto_down_50", "type": "asset_class_shock", "label": "Crypto assets -50%", "asset_class": "crypto", "shock_pct": -0.50},
    {"key": "largest_position_down_30", "type": "concentration_shock", "label": "Largest position -30%", "top_n": 1,
     "shock_pct": -0.30},
    {"key": "worst_20d_window", "type": "historical_window", "label": "Replay worst 20-day window in history", "window_days": 20},
]
SCENARIO_TYPES = {"market_decline", "volatility_shock", "rate_shock", "fx_shock", "sector_shock",
                  "asset_class_shock", "concentration_shock", "custom", "historical_window"}
EQUITY_LIKE = {"equity", "etf", "equity_index"}


class StressError(ValueError):
    pass


def _per_asset(positions, shocks: dict, notes: dict | None = None) -> dict:
    total_before = sum(p["value"] for p in positions)
    rows, pnl_total = [], 0.0
    for p in positions:
        s = shocks.get(p["symbol"], 0.0)
        s = max(-1.0, s)
        pnl = p["value"] * s
        pnl_total += pnl
        rows.append({"symbol": p["symbol"], "value_before": round(p["value"], 2), "shock_pct": round_or_none(s),
                     "pnl": round(pnl, 2), "value_after": round(p["value"] + pnl, 2),
                     "note": (notes or {}).get(p["symbol"], "")})
    return {"positions": sorted(rows, key=lambda r: r["pnl"]), "pnl": round(pnl_total, 2),
            "pnl_pct": round_or_none(pnl_total / total_before if total_before else None),
            "value_before": round(total_before, 2), "value_after": round(total_before + pnl_total, 2)}


def apply_scenario(positions: list[dict], scenario: dict, context: dict | None = None) -> dict:
    """Apply one scenario. ``context`` may carry 'port_sigma', 'confidence', 'dates'."""
    context = context or {}
    stype = scenario.get("type")
    if stype not in SCENARIO_TYPES:
        raise StressError(f"Unknown scenario type '{stype}'.")
    if not positions:
        raise StressError("Portfolio has no priced positions to stress.")
    shocks, notes = {}, {}
    if stype == "market_decline":
        m = float(scenario["shock_pct"])
        for p in positions:
            if p.get("asset_class") in EQUITY_LIKE or p.get("asset_class") == "crypto":
                b = p.get("beta")
                b = 1.0 if b is None else b
                shocks[p["symbol"]] = b * m
                notes[p["symbol"]] = f"beta {b:.2f} x market {m:.0%}"
            else:
                b = p.get("beta") or 0.0
                shocks[p["symbol"]] = b * m
                notes[p["symbol"]] = f"empirical beta {b:.2f} to market proxy"
    elif stype == "volatility_shock":
        k = float(scenario.get("multiplier", 2.0))
        sigma = context.get("port_sigma")
        conf = context.get("confidence", 0.95)
        res = _per_asset(positions, {})
        if sigma:
            z = norm_ppf(conf)
            floor = scenario.get("correlation_floor")
            res["var_before"] = round(z * sigma * res["value_before"], 2)
            stressed = sigma * k
            if floor is not None and context.get("port_sigma_corr_floor"):
                stressed = context["port_sigma_corr_floor"] * k
            res["var_after"] = round(z * stressed * res["value_before"], 2)
            res["note"] = (f"Instantaneous P&L is zero; 1-day parametric VaR({conf:.0%}) rises from "
                           f"{res['var_before']:,.0f} to {res['var_after']:,.0f} when volatility x{k:g}"
                           + (f" and pairwise correlations are floored at {floor}." if floor is not None else "."))
        return res
    elif stype == "rate_shock":
        dy = float(scenario["bps"]) / 10_000.0
        for p in positions:
            d = p.get("duration_years")
            if d:
                shocks[p["symbol"]] = -d * dy
                notes[p["symbol"]] = f"duration {d:g}y x {dy:+.2%}"
            elif p.get("rate_beta") is not None:
                shocks[p["symbol"]] = p["rate_beta"] * dy
                notes[p["symbol"]] = f"empirical sensitivity {p['rate_beta']:.2f} per 1.00 yield change"
    elif stype == "fx_shock":
        mv = float(scenario["usd_move_pct"])
        for p in positions:
            e = p.get("fx_exposure") or 0.0
            if e:
                shocks[p["symbol"]] = -e * mv / (1 + mv) if mv > -1 else -1.0
                notes[p["symbol"]] = f"{e:.0%} non-USD exposure"
    elif stype == "sector_shock":
        sector = str(scenario["sector"]).lower()
        for p in positions:
            if (p.get("sector") or "").lower() == sector:
                shocks[p["symbol"]] = float(scenario["shock_pct"])
    elif stype == "asset_class_shock":
        ac = str(scenario["asset_class"]).lower()
        for p in positions:
            if (p.get("asset_class") or "").lower() == ac:
                shocks[p["symbol"]] = float(scenario["shock_pct"])
    elif stype == "concentration_shock":
        n = int(scenario.get("top_n", 1))
        for p in sorted(positions, key=lambda x: -x["value"])[:n]:
            shocks[p["symbol"]] = float(scenario["shock_pct"])
            notes[p["symbol"]] = "largest position"
    elif stype == "custom":
        for sym, s in (scenario.get("shocks") or {}).items():
            if not -1.0 <= float(s) <= 5.0:
                raise StressError("Custom shocks must be between -100% and +500%.")
            shocks[str(sym).upper()] = float(s)
    elif stype == "historical_window":
        w = int(scenario.get("window_days", 20))
        rets = [p.get("returns") or [] for p in positions]
        t = min((len(r) for r in rets), default=0)
        if t < w + 5:
            raise StressError("Not enough aligned history for a historical window replay.")
        total = sum(p["value"] for p in positions)
        weights = [p["value"] / total for p in positions]
        worst, worst_start = math.inf, 0
        for start in range(0, t - w + 1):
            g = 0.0
            for i, r in enumerate(rets):
                cum = 1.0
                for x in r[start:start + w]:
                    cum *= 1 + x
                g += weights[i] * (cum - 1)
            if g < worst:
                worst, worst_start = g, start
        for i, p in enumerate(positions):
            cum = 1.0
            for x in rets[i][worst_start:worst_start + w]:
                cum *= 1 + x
            shocks[p["symbol"]] = cum - 1
        dates = context.get("dates")
        res = _per_asset(positions, shocks)
        if dates and len(dates) >= worst_start + w:
            res["window"] = {"start": str(dates[worst_start]), "end": str(dates[worst_start + w - 1])}
        return res
    return _per_asset(positions, shocks, notes)
