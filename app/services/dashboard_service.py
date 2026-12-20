"""Executive overview: aggregates live application services (no hard-coded figures)."""
from __future__ import annotations

from sqlalchemy import select

from ..extensions import db
from ..models import Portfolio
from ..utilities.http import ApiError
from . import (aml_service, backtest_service, case_service, fraud_service, market_service, ml_service,
               portfolio_service, risk_service)
from .data_service import registry

TILE_ORDER = ["VTI", "SPX", "NDX", "AAPL", "AMZN", "TSLA", "BTC-USD", "EURUSD", "VIX", "WTI", "BRENT"]


def executive_summary(user, portfolio_id: int | None = None) -> dict:
    assets = market_service.list_assets()
    order = {s: i for i, s in enumerate(TILE_ORDER)}
    market = sorted([a for a in assets if a.get("as_of")], key=lambda a: order.get(a["symbol"], 99))
    out = {"market": market, "macro": market_service.macro_highlights(), "portfolio": None, "risk": None,
           "portfolios": [], "signals": [], "predictions": [], "models": []}
    if user.has_permission("portfolio:read"):
        out["portfolios"] = portfolio_service.list_portfolios(user)
        pid = portfolio_id or (out["portfolios"][0]["id"] if out["portfolios"] else None)
        if pid:
            try:
                snap = portfolio_service.snapshot(pid, user)
                ts = portfolio_service.timeseries(pid, user)
                tail = 260
                out["portfolio"] = {
                    "id": pid, "name": snap["portfolio"]["name"], "type": snap["portfolio"]["type"],
                    "total_value": snap["total_value"], "market_value": snap["market_value"], "cash": snap["cash_balance"],
                    "unrealized_pnl": snap["unrealized_pnl"], "realized_pnl": snap["realized_pnl"],
                    "day_pnl_estimate": snap["day_pnl_estimate"], "as_of": snap["as_of"], "warnings": snap["warnings"],
                    "allocation": snap["allocation"]["asset_class"], "sector_allocation": snap["allocation"]["sector"],
                    "holdings": snap["holdings"][:8], "concentration": snap["concentration"],
                    "period_returns": ts.get("period_returns"), "benchmark": ts.get("benchmark", {}).get("symbol"),
                    "benchmark_returns": ts.get("benchmark", {}).get("period_returns"),
                    "chart": {"dates": ts.get("dates", [])[-tail:], "index": ts.get("index", [])[-tail:],
                              "benchmark": (ts.get("benchmark") or {}).get("index", [])[-tail:],
                              "drawdown": ts.get("drawdown", [])[-tail:]},
                }
            except ApiError as exc:
                out["portfolio"] = {"id": pid, "error": exc.message}
            if user.has_permission("risk:read") and out["portfolio"] and "error" not in out["portfolio"]:
                rep = risk_service.latest_report_for(pid)
                if rep:
                    s = rep["metrics"]["summary"]
                    out["risk"] = {"report_id": rep["id"], "as_of": rep["as_of_date"], "confidence": rep["confidence"],
                                   "historical_var": s["historical_var"], "historical_var_amount": s["historical_var_amount"],
                                   "historical_es_amount": s["historical_es_amount"],
                                   "annualized_volatility": s["annualized_volatility"], "max_drawdown": s["max_drawdown"],
                                   "portfolio_beta": rep["metrics"].get("portfolio_beta"),
                                   "top_contributor": rep["contributions"][0] if rep["contributions"] else None,
                                   "created_at": rep["created_at"]}
    out["signals"] = backtest_service.latest_signals()
    if user.has_permission("ml:read"):
        out["predictions"] = ml_service.list_predictions(limit=8)
        out["models"] = ml_service.list_models(status="active")[:8]
    out["fraud"] = fraud_service.stats() if user.has_permission("fraud:read") else {"open": None, "restricted": True}
    out["aml"] = aml_service.stats() if user.has_permission("aml:read") else {"open": None, "restricted": True}
    out["cases"] = case_service.stats() if user.has_permission("cases:read") else {"open": None, "restricted": True}
    out["data_freshness"] = [{k: s[k] for k in ("key", "name", "category", "data_nature", "timeliness", "last_success_at",
                                                "last_status", "record_count")} for s in registry()
                             if s["last_attempt_at"] or s["record_count"]]
    out["unusual_volatility"] = market_service.unusual_volatility(1.5)[:5]
    return out
