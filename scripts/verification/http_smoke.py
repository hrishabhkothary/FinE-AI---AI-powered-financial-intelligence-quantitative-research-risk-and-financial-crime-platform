"""HTTP-level smoke test of a set-up FinE AI installation (no running server needed).

Signs in as ``demo_admin`` through Flask's test client against your local database, opens all
15 pages, calls the read-only GET endpoints below and a set of compute / report POST endpoints,
and reports every unexpected response. It changes your database exactly as a user clicking the
same buttons would: one VaR computation, one stress test, one optimisation, one screening and
several generated reports.

Usage (from the FinE_AI folder, after setup.bat):
    .venv\\Scripts\\python.exe scripts\\verification\\http_smoke.py [--json-out results.json]
Exit code 0 = no failures.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

PAGES = ["/", "/market", "/quant", "/backtesting", "/portfolio", "/optimization", "/risk", "/predictive", "/fraud",
         "/aml", "/cases", "/copilot", "/data-sources", "/reports", "/settings"]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--json-out", default=None, help="write a machine-readable summary to this file")
    args = ap.parse_args()

    from app import create_app

    app = create_app(overrides={"WTF_CSRF_ENABLED": False, "RATELIMIT_ENABLED": False})
    cred_file = Path(app.config["INSTANCE_DIR"]) / "DEMO_CREDENTIALS.txt"
    if not cred_file.exists():
        print("instance/DEMO_CREDENTIALS.txt not found - run setup.bat first.")
        return 2
    match = re.search(r"demo_admin\s+role=admin\s+password=(\S+)", cred_file.read_text(encoding="utf-8"))
    if not match:
        print("demo_admin credentials not found in instance/DEMO_CREDENTIALS.txt.")
        return 2
    client = app.test_client()
    results: list[dict] = []
    t0 = time.perf_counter()

    def record(kind: str, target: str, status: int | None, ok: bool, detail: str = "") -> None:
        results.append({"kind": kind, "target": target, "status": status, "ok": ok, "detail": detail[:300]})
        if not ok:
            print(f"FAIL {kind:5s} {target} -> {status} {detail[:300]}")

    r = client.post("/login", data={"username": "demo_admin", "password": match.group(1)})
    record("login", "/login", r.status_code, r.status_code == 302 and r.headers.get("Location", "").endswith("/"))

    for path in PAGES:
        r = client.get(path)
        record("page", path, r.status_code, r.status_code == 200 and b"<script src" in r.data)

    def data(url: str):
        resp = client.get(url)
        return resp.get_json(silent=True).get("data") if resp.status_code == 200 and resp.is_json else None

    def first_id(url: str):
        d = data(url)
        items = d.get("items", []) if isinstance(d, dict) else (d or [])
        return items[0].get("id") if items and isinstance(items[0], dict) else None

    ids = {"portfolio": first_id("/api/v1/portfolios"), "backtest": first_id("/api/v1/backtests"),
           "model": first_id("/api/v1/ml/models"), "risk_report": first_id("/api/v1/risk/reports"),
           "fraud_alert": first_id("/api/v1/fraud/alerts"), "aml_alert": first_id("/api/v1/aml/alerts"),
           "customer": first_id("/api/v1/aml/customers"), "case": first_id("/api/v1/cases")}
    backtests = data("/api/v1/backtests") or []
    bt_ids = [b["id"] for b in backtests[:2]] if isinstance(backtests, list) else []
    assets = data("/api/v1/market/assets") or []
    priced = [x["symbol"] for x in assets if isinstance(x, dict) and x.get("as_of")]
    investable = [x["symbol"] for x in assets if isinstance(x, dict) and x.get("as_of") and x.get("investable")]
    preferred = [s for s in ("AAPL", "VTI", "AMZN", "BTC-USD") if s in investable]
    basket = (preferred + [s for s in investable if s not in preferred])[:4]
    sym = basket[0] if basket else (priced[0] if priced else "AAPL")
    companies = data("/api/v1/companies") or []
    ticker = next((c["ticker"] for c in companies if isinstance(c, dict) and c.get("ticker") == "AAPL"),
                  companies[0]["ticker"] if companies and isinstance(companies[0], dict) else None)
    # drift monitoring and on-demand prediction exist only for price-based models (others answer 409 by design)
    models = data("/api/v1/ml/models") or []
    ids["price_model"] = next((m["id"] for m in models if m.get("task") in ("return_forecast", "volatility_forecast",
                                                                            "trend_classification")
                               and m.get("algorithm") != "ewma"), None)

    gets = ["/api/v1/health", "/api/v1/me", "/api/v1/openapi.json", "/api/v1/dashboard", "/api/v1/market/assets",
            f"/api/v1/market/assets/{sym}/history", "/api/v1/market/signals", "/api/v1/market/factors",
            "/api/v1/market/volatility", f"/api/v1/market/correlation?symbols={','.join(basket[:3] or [sym])}", "/api/v1/macro/series",
            "/api/v1/macro/series/UST_10Y", "/api/v1/macro/highlights", "/api/v1/companies", "/api/v1/strategies", "/api/v1/backtests", "/api/v1/signals/latest",
            "/api/v1/portfolios", "/api/v1/risk/scenarios", "/api/v1/risk/reports", "/api/v1/credit/summary",
            "/api/v1/credit/exposures", "/api/v1/ml/catalog", "/api/v1/ml/models", "/api/v1/ml/predictions",
            "/api/v1/fraud/config", "/api/v1/fraud/alerts", "/api/v1/fraud/stats", "/api/v1/aml/config",
            "/api/v1/aml/alerts", "/api/v1/aml/stats", "/api/v1/aml/customers", "/api/v1/screening/status",
            "/api/v1/screening/results", "/api/v1/screening/watchlist?q=bank", "/api/v1/cases", "/api/v1/cases/stats",
            "/api/v1/copilot/status", "/api/v1/copilot/conversations", "/api/v1/data/sources", "/api/v1/data/jobs",
            "/api/v1/reports/types", "/api/v1/reports", "/api/v1/admin/system", "/api/v1/admin/users",
            "/api/v1/admin/audit"]
    templated = [("portfolio", "/api/v1/portfolios/{}"), ("portfolio", "/api/v1/portfolios/{}/performance"),
                 ("portfolio", "/api/v1/portfolios/{}/trades"), ("portfolio", "/api/v1/portfolios/{}/correlation"),
                 ("backtest", "/api/v1/backtests/{}"), ("risk_report", "/api/v1/risk/reports/{}"),
                 ("model", "/api/v1/ml/models/{}"), ("price_model", "/api/v1/ml/models/{}/drift"),
                 ("fraud_alert", "/api/v1/fraud/alerts/{}"), ("aml_alert", "/api/v1/aml/alerts/{}"),
                 ("customer", "/api/v1/aml/customers/{}"), ("case", "/api/v1/cases/{}")]
    for key, tpl in templated:
        if ids[key] is None:
            record("get", tpl, None, False, f"no {key} exists - was the demo pipeline run?")
        else:
            gets.append(tpl.format(ids[key]))
    if ticker:
        gets.append(f"/api/v1/companies/{ticker}/fundamentals")
    else:
        record("get", "/api/v1/companies/{ticker}/fundamentals", None, True, "skipped: no SEC company data loaded")
    for url in gets:
        r = client.get(url)
        record("get", url, r.status_code, r.status_code == 200 and r.is_json,
               "" if r.status_code == 200 else r.get_data(as_text=True))

    pid, mid, cid, rid = ids["portfolio"], ids["model"], ids["case"], ids["risk_report"]
    posts =[("/api/v1/market/indicators", {"symbol": sym, "indicators": [
                {"name": "sma", "window": 50}, {"name": "rsi"}, {"name": "macd"}, {"name": "bollinger"},
                {"name": "atr"}, {"name": "obv"}]}),
             ("/api/v1/optimize", {"symbols": basket, "method": "max_sharpe", "max_weight": 0.4 if len(basket) >= 3 else 1.0}),
             ("/api/v1/screening/screen", {"name": "Bank Melli", "entity_type": "business"}),
             ("/api/v1/reports", {"type": "executive", "format": "pdf", "params": {}}),
             ("/api/v1/reports", {"type": "fraud_alerts", "format": "pdf", "params": {}}),
             ("/api/v1/reports", {"type": "data_quality", "format": "pdf", "params": {}})]
    if pid:
        posts += [(f"/api/v1/risk/{pid}/compute", {"confidence": 0.95, "simulations": 2000}),
                  (f"/api/v1/risk/{pid}/stress", {}),
                  ("/api/v1/reports", {"type": "portfolio", "format": "pdf", "params": {"portfolio_id": pid}}),
                  ("/api/v1/reports", {"type": "stress", "format": "json", "params": {"portfolio_id": pid}})]
    if len(bt_ids) == 2:
        posts += [("/api/v1/backtests/compare", {"ids": bt_ids}),
                  ("/api/v1/reports", {"type": "backtest", "format": "csv", "params": {"run_id": bt_ids[0]}})]
    if mid:
        posts.append(("/api/v1/reports", {"type": "model", "format": "pdf", "params": {"model_id": mid}}))
    if ids["price_model"]:
        posts.append((f"/api/v1/ml/models/{ids['price_model']}/predict", {}))
    if cid:
        posts.append(("/api/v1/reports", {"type": "aml_case", "format": "pdf", "params": {"case_id": cid}}))
    if rid:
        posts.append(("/api/v1/reports", {"type": "risk", "format": "pdf", "params": {"report_id": rid}}))
    report_ids = []
    for url, body in posts:
        r = client.post(url, json=body)
        okay = r.status_code in (200, 201, 202)
        record("post", url + (f" [{body.get('type')}/{body.get('format')}]" if url.endswith("/reports") else ""),
               r.status_code, okay, "" if okay else r.get_data(as_text=True))
        if okay and url.endswith("/reports"):
            rep = (r.get_json(silent=True) or {}).get("data") or {}
            if rep.get("id"):
                report_ids.append((rep["id"], body["format"]))
    signatures = {"pdf": b"%PDF", "json": b"{", "csv": None}
    for rep_id, fmt in report_ids:
        r = client.get(f"/api/v1/reports/{rep_id}/download")
        sig = signatures.get(fmt)
        good = r.status_code == 200 and (sig is None or r.data.startswith(sig)) and len(r.data) > 0
        record("file", f"/api/v1/reports/{rep_id}/download ({fmt})", r.status_code, good,
               "" if good else r.get_data(as_text=True)[:200])

    failures = [x for x in results if not x["ok"]]
    skipped = [x for x in results if x["detail"].startswith("skipped")]
    counts = {k: sum(1 for x in results if x["kind"] == k) for k in ("login", "page", "get", "post", "file")}
    seconds = round(time.perf_counter() - t0, 1)
    print(f"HTTP smoke test: {len(results)} checks ({counts['page']} pages, {counts['get']} GET, {counts['post']} POST, "
          f"{counts['file']} downloads) in {seconds}s - {len(failures)} failure(s), {len(skipped)} skipped (no data of that kind).")
    if args.json_out:
        Path(args.json_out).write_text(json.dumps({"checks": len(results), "failures": len(failures), "skipped": len(skipped), "symbols_used": basket or [sym],
                                                   "counts": counts,
                                                   "seconds": seconds, "results": results}, indent=2), encoding="utf-8")
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
