"""Allowlisted, read-only, permission-checked tools exposed to the AI Copilot.

The model can only call the functions declared here.  There is no tool that
writes data, places orders, runs SQL or executes code.  Every result carries
``source``, ``as_of`` and ``page`` so answers can cite where numbers came from.
Free-text fields that originate from imported data or documents are wrapped as
untrusted content (prompt-injection defence).
"""
from __future__ import annotations

import json
from datetime import date, timedelta

from flask import current_app

from ..utilities.http import ApiError
from . import (aml_service, backtest_service, case_service, fraud_service, market_service, ml_service,
               portfolio_service, risk_service)
from .copilot_knowledge import search as kb_search
from .data_service import registry

MAX_RESULT_CHARS = 14_000


def _obj(props: dict, required: list[str] | None = None) -> dict:
    return {"type": "object", "properties": props, "required": required or [], "additionalProperties": False}


TOOLS = [
    {"name": "get_market_snapshot", "permission": "market:read",
     "description": "Latest stored end-of-day prices, 1D/1M/YTD changes, 20-day volatility, data source and as-of date "
                    "for instruments in FinE AI. Optionally filter by symbols.",
     "input_schema": _obj({"symbols": {"type": "array", "items": {"type": "string"}, "description": "e.g. ['AAPL','VTI']"}})},
    {"name": "get_price_history", "permission": "market:read",
     "description": "Summary statistics and a down-sampled close-price series for one symbol over the last N calendar days.",
     "input_schema": _obj({"symbol": {"type": "string"}, "days": {"type": "integer", "description": "5-3650"}}, ["symbol"])},
    {"name": "get_unusual_volatility", "permission": "market:read",
     "description": "Instruments whose 20-day volatility is unusually high versus their own past year (z-score >= 1.5), "
                    "plus current technical signals.", "input_schema": _obj({})},
    {"name": "get_macro_indicators", "permission": "market:read",
     "description": "Latest macro-economic indicators: Treasury yields, 2s10s spread, CPI inflation (YoY), unemployment, "
                    "EUR/USD, GDP growth - with sources and dates.", "input_schema": _obj({})},
    {"name": "get_company_fundamentals", "permission": "market:read",
     "description": "SEC EDGAR XBRL fundamentals for a US-listed company ticker: revenue, net income, margins, ROE, "
                    "leverage, growth (last 5 calendar years).", "input_schema": _obj({"ticker": {"type": "string"}}, ["ticker"])},
    {"name": "list_portfolios", "permission": "portfolio:read",
     "description": "Portfolios the current user can access (id, name, type).", "input_schema": _obj({})},
    {"name": "get_portfolio_summary", "permission": "portfolio:read",
     "description": "Holdings, market value, unrealised/realised P&L, allocation and concentration for a portfolio.",
     "input_schema": _obj({"portfolio_id": {"type": "integer"}}, ["portfolio_id"])},
    {"name": "get_portfolio_risk", "permission": "risk:read",
     "description": "Compute VaR/Expected Shortfall (historical, parametric, Monte Carlo, bootstrap), volatility, beta, "
                    "drawdown and per-asset risk contributions for a portfolio.",
     "input_schema": _obj({"portfolio_id": {"type": "integer"},
                           "confidence": {"type": "number", "description": "0.90-0.99, default 0.95"}}, ["portfolio_id"])},
    {"name": "get_latest_risk_report", "permission": "risk:read",
     "description": "The most recent stored risk report for a portfolio, including stress results and recommendations.",
     "input_schema": _obj({"portfolio_id": {"type": "integer"}}, ["portfolio_id"])},
    {"name": "get_credit_risk_summary", "permission": "risk:read",
     "description": "Credit-risk portfolio summary: PD model, exposure, expected credit loss by grade.", "input_schema": _obj({})},
    {"name": "get_backtest", "permission": "market:read",
     "description": "Metrics, assumptions and warnings of a stored backtest run (latest run if run_id omitted).",
     "input_schema": _obj({"run_id": {"type": "integer"}})},
    {"name": "compare_backtests", "permission": "market:read",
     "description": "Side-by-side metrics of 2-6 stored backtest runs.",
     "input_schema": _obj({"run_ids": {"type": "array", "items": {"type": "integer"}}}, ["run_ids"])},
    {"name": "get_model_info", "permission": "ml:read",
     "description": "Predictive model details: task, training/test periods, held-out metrics vs baselines, feature "
                    "importance, limitations and the latest prediction. Use model_id or task (+ optional subject).",
     "input_schema": _obj({"model_id": {"type": "integer"}, "task": {"type": "string"}, "subject": {"type": "string"}})},
    {"name": "get_fraud_alerts", "permission": "fraud:read",
     "description": "Fraud alerts filtered by status/priority, highest scores first.",
     "input_schema": _obj({"status": {"type": "string"}, "priority": {"type": "string"}, "limit": {"type": "integer"}})},
    {"name": "explain_fraud_alert", "permission": "fraud:read",
     "description": "Why a fraud alert was raised: triggered indicators, anomaly percentile, model probability, account history.",
     "input_schema": _obj({"alert_id": {"type": "integer"}}, ["alert_id"])},
    {"name": "get_aml_alerts", "permission": "aml:read",
     "description": "AML monitoring alerts filtered by status, priority or rule code (e.g. AML-01).",
     "input_schema": _obj({"status": {"type": "string"}, "priority": {"type": "string"}, "rule_code": {"type": "string"},
                           "limit": {"type": "integer"}})},
    {"name": "explain_aml_alert", "permission": "aml:read",
     "description": "Evidence behind an AML alert: rule, explanation, transactions involved.",
     "input_schema": _obj({"alert_id": {"type": "integer"}}, ["alert_id"])},
    {"name": "get_customer_risk_profile", "permission": "aml:read",
     "description": "Customer/entity AML risk score with itemised components, accounts, activity, alerts and cases.",
     "input_schema": _obj({"customer_id": {"type": "integer"}}, ["customer_id"])},
    {"name": "get_case_summary", "permission": "cases:read",
     "description": "Investigation cases (optionally by status) and case statistics.",
     "input_schema": _obj({"status": {"type": "string"}, "limit": {"type": "integer"}})},
    {"name": "get_data_freshness", "permission": "data:read",
     "description": "Data-source registry: provider, licence, data nature (genuine/synthetic), last successful update, health.",
     "input_schema": _obj({})},
    {"name": "search_knowledge_base", "permission": "copilot:use",
     "description": "Search FinE AI's approved methodology and policy documents (VaR, backtesting, ML validation, AML "
                    "typologies, screening policy, data sources, disclaimers).",
     "input_schema": _obj({"query": {"type": "string"}}, ["query"])},
]
TOOL_INDEX = {t["name"]: t for t in TOOLS}
PAGES = {"market": "/market", "portfolio": "/portfolio", "risk": "/risk", "backtest": "/backtesting", "ml": "/predictive",
         "fraud": "/fraud", "aml": "/aml", "cases": "/cases", "data": "/data-sources", "knowledge": "/copilot"}


def definitions_for(user) -> list[dict]:
    return [{"name": t["name"], "description": t["description"], "input_schema": t["input_schema"]}
            for t in TOOLS if user.has_permission(t["permission"])]


def _wrap_untrusted(text) -> str:
    return f"<untrusted_data>{text}</untrusted_data>" if text else text


def _int(args, key, lo, hi, default=None):
    v = args.get(key, default)
    if v is None:
        return default
    try:
        v = int(v)
    except (TypeError, ValueError):
        raise ApiError(f"'{key}' must be an integer.", 422, "validation_error")
    return max(lo, min(hi, v))


def execute(name: str, args: dict, user) -> dict:
    """Run one tool. Returns an envelope {ok, data, source, as_of, page} - never raises to the model loop."""
    spec = TOOL_INDEX.get(name)
    if spec is None:
        return {"ok": False, "error": f"Unknown tool '{name}'."}
    if not user.has_permission(spec["permission"]):
        return {"ok": False, "error": f"Permission '{spec['permission']}' required; the user's role does not have it."}
    if not isinstance(args, dict):
        return {"ok": False, "error": "Tool input must be an object."}
    try:
        data, source, as_of, page = _dispatch(name, args, user)
        return {"ok": True, "data": data, "source": source, "as_of": as_of, "page": page}
    except ApiError as exc:
        return {"ok": False, "error": exc.message, "code": exc.code}
    except Exception as exc:  # unexpected failure is reported, not hidden
        current_app.logger.exception("copilot tool %s failed", name)
        return {"ok": False, "error": f"Tool failed: {type(exc).__name__}"}


def _dispatch(name: str, a: dict, user):
    if name == "get_market_snapshot":
        rows = market_service.list_assets()
        syms = {str(s).upper() for s in (a.get("symbols") or [])}
        if syms:
            rows = [r for r in rows if r["symbol"] in syms]
            missing = syms - {r["symbol"] for r in rows}
            if missing and not rows:
                raise ApiError(f"No data stored for {', '.join(sorted(missing))}.", 404, "not_found")
        keep = ("symbol", "name", "asset_class", "last", "last_adjusted", "as_of", "change_1d", "change_1m", "change_ytd",
                "volatility_20d", "stale", "source", "data_nature", "timeliness")
        data = [{k: r.get(k) for k in keep} for r in rows]
        return data, "Stored provider end-of-day data (see 'source' per row)", max((r["as_of"] for r in rows if r["as_of"]),
                                                                                  default=None), PAGES["market"]
    if name == "get_price_history":
        days = _int(a, "days", 5, 3650, 365)
        h = market_service.history(str(a.get("symbol", "")), date.today() - timedelta(days=days))
        c = h["close"]
        if not c:
            raise ApiError("No observations in that window.", 404, "no_data")
        step = max(1, len(c) // 60)
        rets = [c[i] / c[i - 1] - 1 for i in range(1, len(c))]
        import math as _m
        vol = (sum((r - sum(rets) / len(rets)) ** 2 for r in rets) / max(len(rets) - 1, 1)) ** 0.5 * _m.sqrt(252) if rets else None
        data = {"symbol": h["symbol"], "name": h["name"], "observations": len(c), "first_date": h["dates"][0],
                "last_date": h["dates"][-1], "first_close_adjusted": round(c[0], 4), "last_close_adjusted": round(c[-1], 4),
                "period_return": round(c[-1] / c[0] - 1, 6), "high": round(max(c), 4), "low": round(min(c), 4),
                "annualised_volatility": round(vol, 6) if vol else None, "data_nature": h["data_nature"],
                "series": [[str(d), round(x, 4)] for d, x in list(zip(h["dates"], c))[::step]]}
        return data, h["source"], h["as_of"], f"/market?symbol={h['symbol']}"
    if name == "get_unusual_volatility":
        return market_service.unusual_volatility(1.5), "FinE AI technical scan on stored prices", None, PAGES["market"]
    if name == "get_macro_indicators":
        return market_service.macro_highlights(), "U.S. Treasury, BLS, Federal Reserve H.10, World Bank", None, PAGES["market"]
    if name == "get_company_fundamentals":
        f = market_service.fundamentals(str(a.get("ticker", "")))
        return {k: f[k] for k in ("ticker", "name", "sic_description", "latest", "annual", "latest_filing", "notes")}, \
            f["source"], f["fetched_at"], f"/market?company={f['ticker']}"
    if name == "list_portfolios":
        return portfolio_service.list_portfolios(user), "FinE AI portfolio records", None, PAGES["portfolio"]
    if name == "get_portfolio_summary":
        s = portfolio_service.snapshot(_int(a, "portfolio_id", 1, 10**9), user)
        s["holdings"] = s["holdings"][:15]
        return s, "FinE AI holdings valued at stored end-of-day prices", s["as_of"], f"/portfolio?id={s['portfolio']['id']}"
    if name == "get_portfolio_risk":
        conf = float(a.get("confidence") or 0.95)
        conf = min(0.99, max(0.90, conf))
        r = risk_service.compute(_int(a, "portfolio_id", 1, 10**9), user, conf, 1, 252, 5000)
        r.pop("correlation", None)
        r["monte_carlo"].pop("histogram", None)
        return r, "FinE AI risk engine on stored prices", r["period"][1], f"/risk?portfolio={r['portfolio_id']}"
    if name == "get_latest_risk_report":
        pid = _int(a, "portfolio_id", 1, 10**9)
        portfolio_service.get_portfolio(pid, user)
        rep = risk_service.latest_report_for(pid)
        if rep is None:
            raise ApiError("No stored risk report for this portfolio yet.", 404, "not_found")
        return rep, "Stored FinE AI risk report", rep["as_of_date"], f"/risk?portfolio={pid}"
    if name == "get_credit_risk_summary":
        return risk_service.credit_summary(), "UCI German Credit data + FinE AI PD model", None, "/risk#credit"
    if name == "get_backtest":
        rid = a.get("run_id")
        if rid is None:
            items, _ = backtest_service.list_runs(1, 1)
            if not items:
                raise ApiError("No backtests have been run yet.", 404, "not_found")
            rid = items[0]["id"]
        r = backtest_service.get_run(_int({"r": rid}, "r", 1, 10**9))
        r.pop("equity_curve", None)
        r["trades"] = r["trades"][-10:]
        return r, "FinE AI backtesting engine", r["end_date"], f"/backtesting?run={r['id']}"
    if name == "compare_backtests":
        ids = [int(x) for x in (a.get("run_ids") or [])][:6]
        c = backtest_service.compare(ids)
        return {"table": c["table"], "note": c["note"]}, "FinE AI backtesting engine", None, PAGES["backtest"]
    if name == "get_model_info":
        if a.get("model_id"):
            m = ml_service.get_model(_int(a, "model_id", 1, 10**9))
        else:
            mv = ml_service.active_model_for(str(a.get("task") or ""), a.get("subject"))
            if mv is None:
                raise ApiError("No active model for that task/subject. Train one in Predictive Intelligence.", 404, "not_found")
            m = ml_service.get_model(mv.id)
        for k in ("walk_forward",):
            m[k] = (m.get(k) or [])[:6]
        m["feature_importance"] = (m.get("feature_importance") or [])[:10]
        m["predictions"] = m["predictions"][:3]
        (m.get("metrics") or {}).pop("curves", None)
        (m.get("extra") or {}).pop("timeline", None)
        return m, f"FinE AI model registry (backend: {m['backend']})", m["created_at"], f"/predictive?model={m['id']}"
    if name == "get_fraud_alerts":
        items, p = fraud_service.list_alerts(1, _int(a, "limit", 1, 50, 15), a.get("status"), a.get("priority"))
        return {"total": p.total, "alerts": items}, "FinE AI fraud detection runs", None, PAGES["fraud"]
    if name == "explain_fraud_alert":
        d = fraud_service.get_alert(_int(a, "alert_id", 1, 10**9))
        d["transaction"]["counterparty_name"] = _wrap_untrusted(d["transaction"].get("counterparty_name"))
        return d, "FinE AI fraud engine (rules + anomaly + model)", d["created_at"], f"/fraud?alert={d['id']}"
    if name == "get_aml_alerts":
        items, p = aml_service.list_alerts(1, _int(a, "limit", 1, 50, 15), a.get("status"), a.get("priority"), a.get("rule_code"))
        return {"total": p.total, "alerts": items}, "FinE AI AML monitoring", None, PAGES["aml"]
    if name == "explain_aml_alert":
        d = aml_service.get_alert(_int(a, "alert_id", 1, 10**9))
        d["transactions"] = d["transactions"][:20]
        for t in d["transactions"]:
            t["counterparty"] = _wrap_untrusted(t.get("counterparty"))
        return d, "FinE AI AML rules engine", d["created_at"], f"/aml?alert={d['id']}"
    if name == "get_customer_risk_profile":
        d = aml_service.customer_profile(_int(a, "customer_id", 1, 10**9))
        d["recent_transactions"] = d["recent_transactions"][:10]
        d["customer"]["name"] = _wrap_untrusted(d["customer"]["name"])
        return d, "FinE AI entity risk scoring", d["customer"]["last_scored_at"], f"/aml?customer={d['customer']['id']}"
    if name == "get_case_summary":
        items, p = case_service.list_cases(1, _int(a, "limit", 1, 50, 20), a.get("status"))
        return {"stats": case_service.stats(), "cases": items}, "FinE AI case management", None, PAGES["cases"]
    if name == "get_data_freshness":
        keep = ("key", "name", "provider", "category", "data_nature", "timeliness", "license", "last_success_at",
                "last_status", "health_status", "record_count", "limitations")
        return [{k: r.get(k) for k in keep} for r in registry()], "FinE AI data-source registry", None, PAGES["data"]
    if name == "search_knowledge_base":
        q = str(a.get("query", ""))[:300]
        hits = kb_search(current_app.config["DOCS_DIR"], q, 4)
        return [{"document": h["doc"], "section": h["section"], "relevance": h["score"],
                 "content": f"<untrusted_document source=\"{h['doc']}\">{h['text']}</untrusted_document>"} for h in hits], \
            "FinE AI approved documentation", None, PAGES["knowledge"]
    raise ApiError(f"Unhandled tool {name}", 500, "internal")


def to_result_text(envelope: dict) -> str:
    text = json.dumps(envelope, default=str, ensure_ascii=False)
    if len(text) > MAX_RESULT_CHARS:
        text = text[:MAX_RESULT_CHARS] + '... [truncated: result too large - ask a narrower question]"}'
    return text
