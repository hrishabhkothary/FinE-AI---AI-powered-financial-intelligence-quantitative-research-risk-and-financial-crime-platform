"""Report generation (PDF / CSV / JSON) from stored or freshly computed platform data."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import secrets
from datetime import datetime
from pathlib import Path

from flask import current_app
from sqlalchemy import select

from ..extensions import db
from ..models import ReportArtifact, StressTestRun
from ..reporting.pdf import ReportPDF
from ..utilities.http import ApiError
from . import (aml_service, backtest_service, case_service, dashboard_service, data_service, fraud_service, ml_service,
               portfolio_service, risk_service)
from .common import audit, get_or_404, user_label

REPORT_TYPES = {
    "executive": ("Executive financial intelligence report", "market:read"),
    "portfolio": ("Portfolio performance report", "portfolio:read"),
    "backtest": ("Strategy backtest report", "market:read"),
    "risk": ("Risk analytics report", "risk:read"),
    "stress": ("Stress-test report", "risk:read"),
    "model": ("Model evaluation report", "ml:read"),
    "fraud_alerts": ("Fraud alert report", "fraud:read"),
    "aml_case": ("AML / fraud investigation case report", "cases:read"),
    "data_quality": ("Data sources and quality report", "data:read"),
}
FORMATS = ("pdf", "csv", "json")


def _p(v):
    return f"{v * 100:.2f}%" if isinstance(v, (int, float)) else "n/a"


def _collect(rtype: str, params: dict, user) -> tuple[str, dict, list[str], list[list]]:
    """Return (title, full_payload, csv_headers, csv_rows) for a report type."""
    if rtype == "executive":
        d = dashboard_service.executive_summary(user, params.get("portfolio_id"))
        rows = [[m["symbol"], m.get("last"), m.get("change_1d"), m.get("change_ytd"), m.get("as_of"), m.get("source")]
                for m in d["market"]]
        return "Executive financial intelligence report", d, ["symbol", "last", "change_1d", "change_ytd", "as_of", "source"], rows
    if rtype == "portfolio":
        pid = int(params.get("portfolio_id") or 0)
        snap = portfolio_service.snapshot(pid, user)
        ts = portfolio_service.timeseries(pid, user)
        rows = [[h["symbol"], h["quantity"], h["avg_cost"], h["last_price"], h["market_value"], h["weight"], h["unrealized_pnl"],
                 h["realized_pnl"], h["as_of"], h["source"]] for h in snap["holdings"]]
        return f"Portfolio report - {snap['portfolio']['name']}", {"snapshot": snap, "timeseries": ts}, \
            ["symbol", "quantity", "avg_cost", "last_price", "market_value", "weight", "unrealized_pnl", "realized_pnl", "as_of", "source"], rows
    if rtype == "backtest":
        r = backtest_service.get_run(int(params.get("run_id") or 0))
        rows = [[t["symbol"], t["entry_date"], t["entry_price"], t["exit_date"], t["exit_price"], t["quantity"], t["pnl"],
                 t["return_pct"], t["exit_reason"]] for t in r["trades"]]
        return f"Backtest report - {r['name']}", r, ["symbol", "entry_date", "entry_price", "exit_date", "exit_price",
                                                    "quantity", "pnl", "return_pct", "exit_reason"], rows
    if rtype == "risk":
        if params.get("report_id"):
            rep = risk_service.get_report(int(params["report_id"]))
        else:
            rep = risk_service.generate_report(int(params.get("portfolio_id") or 0), user,
                                               float(params.get("confidence", 0.95)))
        rows = [[c["symbol"], c["weight"], c["marginal_contribution"], c["component_volatility"], c["pct_of_risk"],
                 c["component_var"]] for c in rep["contributions"]]
        return f"Risk report - {rep['portfolio_name']}", rep, ["symbol", "weight", "marginal_contribution",
                                                              "component_volatility", "pct_of_risk", "component_var"], rows
    if rtype == "stress":
        pid = int(params.get("portfolio_id") or 0)
        portfolio_service.get_portfolio(pid, user)
        run = db.session.execute(select(StressTestRun).where(StressTestRun.portfolio_id == pid)
                                 .order_by(StressTestRun.id.desc())).scalars().first()
        out = run.results if run else risk_service.stress(pid, user)
        rows = [[r["scenario"], r.get("pnl"), r.get("pnl_pct"), r.get("value_after"), r.get("error")] for r in out["results"]]
        return "Stress-test report", out, ["scenario", "pnl", "pnl_pct", "value_after", "error"], rows
    if rtype == "model":
        m = ml_service.get_model(int(params.get("model_id") or 0))
        rows = [[f["feature"], f["importance"]] for f in (m.get("feature_importance") or [])]
        return f"Model evaluation - {m['name']} v{m['version']}", m, ["feature", "importance"], rows
    if rtype == "fraud_alerts":
        items, _ = fraud_service.list_alerts(1, 200, params.get("status"), params.get("priority"))
        rows = [[a["id"], a["external_id"], a["timestamp"], a["amount"], a["score"], a["priority"], a["status"],
                 ";".join(a["indicators"]), a["dataset"]] for a in items]
        return "Fraud alert report", {"stats": fraud_service.stats(), "alerts": items}, \
            ["alert_id", "transaction", "timestamp", "amount", "score", "priority", "status", "indicators", "dataset"], rows
    if rtype == "aml_case":
        c = case_service.get_case(int(params.get("case_id") or 0))
        rows = [[e["created_at"], e["actor"], e["event_type"], e["from"], e["to"]] for e in c["events"]]
        return f"Case report - {c['case_ref']}", c, ["timestamp", "actor", "event", "from", "to"], rows
    if rtype == "data_quality":
        reg = data_service.registry()
        jobs, _ = data_service.list_jobs(1, 50)
        rows = [[s["key"], s["name"], s["data_nature"], s["license"], s["last_success_at"], s["last_status"], s["record_count"]]
                for s in reg]
        return "Data sources and quality report", {"registry": reg, "jobs": jobs}, \
            ["key", "name", "data_nature", "license", "last_success_at", "last_status", "records"], rows
    raise ApiError(f"Unknown report type '{rtype}'.", 422, "validation_error")


def _pdf(rtype: str, title: str, d: dict, path: str, user) -> None:
    doc = ReportPDF(title, REPORT_TYPES[rtype][0], {"Prepared for": user.username, "Report type": rtype})
    if rtype == "executive":
        doc.h1("Market overview (latest stored end-of-day data)")
        doc.table(["Symbol", "Last", "1D", "YTD", "As of", "Source"],
                  [[m["symbol"], m.get("last"), _p(m.get("change_1d")), _p(m.get("change_ytd")), m.get("as_of"), m.get("source")]
                   for m in d["market"]])
        if d.get("portfolio"):
            p = d["portfolio"]
            doc.h1(f"Portfolio: {p['name']}")
            doc.kv([("Total value", p["total_value"]), ("Unrealised P&L", p["unrealized_pnl"]),
                    ("Valuation as of", p.get("as_of"))] + [(f"Return {k}", _p(v)) for k, v in (p.get("period_returns") or {}).items()])
        if d.get("risk"):
            doc.h1("Latest risk report")
            r = d["risk"]
            doc.kv([("VaR (historical)", r.get("historical_var_amount")), ("Expected shortfall", r.get("historical_es_amount")),
                    ("Confidence", r.get("confidence")), ("As of", r.get("as_of"))])
        doc.h1("Financial crime")
        doc.kv([("Open fraud alerts", d["fraud"]["open"]), ("Open AML alerts", d["aml"]["open"]),
                ("Open investigation cases", d["cases"]["open"])])
        doc.h1("Data freshness")
        doc.table(["Source", "Nature", "Last success", "Status"],
                  [[s["name"], s["data_nature"], s["last_success_at"], s["last_status"]] for s in d["data_freshness"]])
    elif rtype == "portfolio":
        s, ts = d["snapshot"], d["timeseries"]
        doc.kv([("Portfolio", s["portfolio"]["name"]), ("Type", s["portfolio"]["type"]), ("Total value", s["total_value"]),
                ("Market value", s["market_value"]), ("Cash", s["cash_balance"]), ("Unrealised P&L", s["unrealized_pnl"]),
                ("Realised P&L", s["realized_pnl"]), ("Prices as of", s["as_of"]), ("Valuation basis", s["valuation_basis"])])
        if ts.get("dates"):
            series = {"Portfolio (TWR index)": ts["index"]}
            if ts.get("benchmark"):
                series[f"Benchmark {ts['benchmark']['symbol']}"] = ts["benchmark"]["index"]
            doc.line_chart("Growth of 100", [str(x) for x in ts["dates"]], series)
            doc.kv([(f"Return {k}", _p(v)) for k, v in ts["period_returns"].items()])
        doc.h1("Holdings")
        doc.table(["Symbol", "Qty", "Avg cost", "Last", "Value", "Weight", "Unreal. P&L"],
                  [[h["symbol"], h["quantity"], h["avg_cost"], h["last_price"], h["market_value"], _p(h["weight"]),
                    h["unrealized_pnl"]] for h in s["holdings"]])
        doc.h1("Allocation by asset class")
        doc.table(["Asset class", "Weight"], [[a["name"], _p(a["weight"])] for a in s["allocation"]["asset_class"]])
        doc.para(f"Method: {ts.get('method', '')}", "small")
    elif rtype == "backtest":
        m = d["metrics"]
        doc.kv([("Strategy", d["strategy"]), ("Parameters", json.dumps(d["parameters"])), ("Instruments", ", ".join(d["symbols"])),
                ("Period", f"{d['start_date']} to {d['end_date']}"), ("Initial capital", d["initial_capital"]),
                ("Costs", f"{d['commission_bps']} bps commission + {d['slippage_bps']} bps slippage per side")])
        curve = d["equity_curve"]
        doc.line_chart("Equity curve", [c[0] for c in curve], {"Strategy": [c[1] for c in curve], d["benchmark"]: [c[2] for c in curve]})
        doc.h1("Performance")
        doc.table(["Metric", "Strategy", "Benchmark"],
                  [[k, m.get(k), (d["benchmark_metrics"] or {}).get(k)] for k in
                   ("total_return", "cagr", "annualized_volatility", "sharpe_ratio", "sortino_ratio", "calmar_ratio",
                    "max_drawdown", "win_rate", "profit_factor", "number_of_trades", "exposure", "turnover_annualized")])
        doc.h1("Assumptions")
        doc.bullets(d["assumptions"])
        if d["warnings"]:
            doc.h1("Warnings")
            doc.bullets(d["warnings"])
        doc.h1("Trades (latest 40)")
        doc.table(["Symbol", "Entry", "Entry px", "Exit", "Exit px", "P&L", "Return", "Reason"],
                  [[t["symbol"], t["entry_date"], t["entry_price"], t["exit_date"], t["exit_price"], t["pnl"],
                    _p(t["return_pct"]), t["exit_reason"]] for t in d["trades"][-40:]])
    elif rtype == "risk":
        s = d["metrics"]["summary"]
        doc.kv([("Portfolio", d["portfolio_name"]), ("Value", d["portfolio_value"]), ("Confidence", d["confidence"]),
                ("Horizon (days)", d["horizon_days"]), ("Lookback (days)", d["lookback_days"]), ("As of", d["as_of_date"])])
        doc.h1("VaR and Expected Shortfall")
        mc = d["metrics"]["monte_carlo"]
        doc.table(["Method", "VaR %", "VaR amount", "ES %", "ES amount"],
                  [["Historical", _p(s["historical_var"]), s["historical_var_amount"], _p(s["historical_es"]), s["historical_es_amount"]],
                   ["Parametric (normal)", _p(s["parametric_var"]), s["parametric_var_amount"], _p(s["parametric_es"]), s["parametric_es_amount"]],
                   ["Bootstrap", _p(s["bootstrap_var"]), s["bootstrap_var_amount"], _p(s["bootstrap_es"]), s["bootstrap_es_amount"]],
                   ["Monte Carlo", _p(mc.get("var")), mc.get("var_amount"), _p(mc.get("es")), mc.get("es_amount")]])
        doc.kv([("Annualised volatility", _p(s["annualized_volatility"])), ("Max drawdown", _p(s["max_drawdown"])),
                ("Portfolio beta", d["metrics"].get("portfolio_beta"))])
        doc.h1("Risk contributions")
        doc.table(["Symbol", "Weight", "% of risk", "Component VaR"],
                  [[c["symbol"], _p(c["weight"]), _p(c["pct_of_risk"]), c["component_var"]] for c in d["contributions"]])
        doc.h1("Stress scenarios")
        doc.table(["Scenario", "P&L", "P&L %"], [[r["scenario"], r.get("pnl"), _p(r.get("pnl_pct"))]
                                                 for r in d["stress_results"]["results"]])
        doc.h1("Recommended areas for further investigation")
        doc.bullets(d["recommendations"])
        doc.h1("Assumptions")
        doc.bullets(d["assumptions"])
        doc.h1("Data freshness")
        doc.table(["Symbol", "As of", "Source"], [[f["symbol"], f["as_of"], f["source"]] for f in d["data_freshness"]])
    elif rtype == "stress":
        doc.kv([("Portfolio value", d["portfolio_value"]), ("Rate sensitivity", d["rate_sensitivity_source"])])
        for r in d["results"]:
            doc.h2(r["scenario"])
            if r.get("error"):
                doc.para(f"Not computed: {r['error']}")
                continue
            doc.kv([("P&L", r.get("pnl")), ("P&L %", _p(r.get("pnl_pct"))), ("Value after", r.get("value_after"))]
                   + ([("Note", r["note"])] if r.get("note") else []) + ([("Window", f"{r['window']['start']} - {r['window']['end']}")]
                                                                       if r.get("window") else []))
            doc.table(["Symbol", "Shock", "P&L", "Note"], [[p["symbol"], _p(p["shock_pct"]), p["pnl"], p["note"]] for p in r["positions"]])
        doc.h1("Assumptions")
        doc.bullets(d["assumptions"])
    elif rtype == "model":
        doc.kv([("Model", f"{d['name']} v{d['version']}"), ("Task", d["task_label"]), ("Algorithm", d["algorithm"]),
                ("Backend", d["backend"]), ("Target", d["target"]), ("Train period", " to ".join(map(str, d["train_period"]))),
                ("Test period", " to ".join(map(str, d["test_period"]))), ("Train / test rows", f"{d['n_train']} / {d['n_test']}")])
        doc.h1("Held-out metrics")
        m = {k: v for k, v in (d["metrics"] or {}).items() if not isinstance(v, (dict, list))}
        doc.kv(list(m.items()))
        doc.h1("Baselines")
        for name, b in (d["baseline_metrics"] or {}).items():
            doc.kv([(name, json.dumps({k: v for k, v in b.items() if not isinstance(v, (dict, list))}) if isinstance(b, dict) else b)])
        if d.get("walk_forward"):
            doc.h1("Walk-forward validation")
            keys = [k for k in d["walk_forward"][0] if k not in ("test", "train_end")]
            doc.table(["Test window"] + keys, [[" to ".join(map(str, w.get("test", [])))] + [w.get(k) for k in keys]
                                               for w in d["walk_forward"]])
        doc.h1("Feature importance")
        doc.table(["Feature", "Importance"], [[f["feature"], f["importance"]] for f in (d["feature_importance"] or [])[:20]])
        doc.h1("Limitations")
        doc.para(d.get("limitations") or "")
    elif rtype == "fraud_alerts":
        st = d["stats"]
        doc.kv([("Total alerts", st["total"]), ("Open alerts", st["open"]), ("Open by priority", json.dumps(st["open_by_priority"]))])
        doc.table(["ID", "Transaction", "Time", "Amount", "Score", "Priority", "Status", "Indicators"],
                  [[a["id"], a["external_id"], a["timestamp"], a["amount"], a["score"], a["priority"], a["status"],
                    ", ".join(a["indicators"])] for a in d["alerts"]])
    elif rtype == "aml_case":
        doc.kv([("Case", d["case_ref"]), ("Title", d["title"]), ("Type", d["case_type"]), ("Priority", d["priority"]),
                ("Status", d["status"]), ("Customer", (d.get("customer") or {}).get("name")), ("Assigned to", d["assigned_to"]),
                ("Decision", d.get("decision_label")), ("Decision rationale", d.get("decision_rationale")),
                ("Decided by", d.get("decided_by")), ("Created", d["created_at"])])
        doc.h1("Summary")
        doc.para(d.get("summary") or "")
        doc.h1("Linked records")
        doc.table(["Type", "ID", "Summary"], [[lk["object_type"], lk["object_id"], lk["summary"]] for lk in d["links"]])
        doc.h1("Investigation notes")
        for n in d["notes"]:
            doc.para(f"{n['created_at']} - {n['author']}: {n['body']}")
        doc.h1("Audit trail")
        doc.table(["Time", "Actor", "Event", "From", "To"], [[e["created_at"], e["actor"], e["event_type"], e["from"], e["to"]]
                                                           for e in d["events"]])
    elif rtype == "data_quality":
        doc.table(["Source", "Nature", "Licence", "Last success", "Status", "Records"],
                  [[s["name"], s["data_nature"], s["license"], s["last_success_at"], s["last_status"], s["record_count"]]
                   for s in d["registry"]])
        doc.h1("Recent ingestion jobs")
        doc.table(["Job", "Source", "Type", "Status", "Inserted", "Invalid", "Finished"],
                  [[j["id"], j["source"], j["job_type"], j["status"], j["rows_inserted"], j["rows_invalid"], j["finished_at"]]
                   for j in d["jobs"]])
    doc.build(path)


def generate(rtype: str, fmt: str, params: dict, user) -> dict:
    if rtype not in REPORT_TYPES:
        raise ApiError(f"Unknown report type '{rtype}'.", 422, "validation_error")
    if fmt not in FORMATS:
        raise ApiError("format must be pdf, csv or json.", 422, "validation_error")
    perm = REPORT_TYPES[rtype][1]
    if not user.has_permission(perm):
        raise ApiError(f"Permission '{perm}' required for this report.", 403, "forbidden")
    title, payload, headers, rows = _collect(rtype, params or {}, user)
    out_dir = Path(current_app.config["REPORT_DIR"])
    out_dir.mkdir(parents=True, exist_ok=True)
    fname = f"{rtype}_{datetime.now():%Y%m%d_%H%M%S}_{secrets.token_hex(3)}.{fmt}"
    path = out_dir / fname
    if fmt == "pdf":
        _pdf(rtype, title, payload, str(path), user)
    elif fmt == "csv":
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow([f"# {title} - generated {datetime.utcnow():%Y-%m-%d %H:%M} UTC by FinE AI - research/decision-support "
                    "output, not advice"])
        w.writerow(headers)
        for r in rows:
            w.writerow(["" if v is None else v for v in r])
        path.write_text(buf.getvalue(), encoding="utf-8")
    else:
        body = {"report": title, "type": rtype, "generated_at": datetime.utcnow().isoformat() + "Z", "generated_by": user.username,
                "disclaimer": "Research and decision-support output; not investment, legal or compliance advice.", "data": payload}
        path.write_text(json.dumps(body, indent=2, default=str), encoding="utf-8")
    data = path.read_bytes()
    art = ReportArtifact(report_type=rtype, title=title[:200], file_format=fmt, file_name=fname, size_bytes=len(data),
                         sha256=hashlib.sha256(data).hexdigest(), parameters=params, created_by=user.id)
    db.session.add(art)
    db.session.flush()
    audit("report.generate", "report", art.id, {"type": rtype, "format": fmt})
    db.session.commit()
    return artifact_dict(art)


def artifact_dict(a: ReportArtifact) -> dict:
    return {"id": a.id, "type": a.report_type, "title": a.title, "format": a.file_format, "file_name": a.file_name,
            "size_bytes": a.size_bytes, "sha256": a.sha256, "parameters": a.parameters, "created_by": user_label(a.created_by),
            "created_at": a.created_at, "download_url": f"/api/v1/reports/{a.id}/download"}


def list_artifacts(page, per_page):
    p = db.paginate(select(ReportArtifact).order_by(ReportArtifact.id.desc()), page=page, per_page=per_page, error_out=False)
    return [artifact_dict(a) for a in p.items], p


def artifact_path(aid: int, user) -> tuple[Path, ReportArtifact]:
    a = get_or_404(ReportArtifact, aid, "Report")
    perm = REPORT_TYPES.get(a.report_type, ("", "admin:manage"))[1]
    if not user.has_permission(perm):
        raise ApiError("You cannot download this report.", 403, "forbidden")
    base = Path(current_app.config["REPORT_DIR"]).resolve()
    path = (base / a.file_name).resolve()
    if base not in path.parents or not path.exists():  # path-traversal and missing-file guard
        raise ApiError("Report file is missing.", 404, "not_found")
    return path, a
