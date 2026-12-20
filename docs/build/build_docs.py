"""Build FinE_AI_Documentation.pdf and FinE_AI_Interview_Pack.pdf.

Sources:
  * docs/manual/*.md and docs/interview/*.md (the text), rendered by docs/build/mdpdf.py;
  * the reference database (read-only) for every data table: sources, instruments, macro series, models,
    detection results and table row counts;
  * verification result files written by the actual runs (JUnit XML, coverage JSON, smoke-test JSON,
    environment JSON) for the testing chapter.
Nothing is typed in by hand: a missing result file is reported as "not run in this build".

Usage (from the FinE_AI folder):
    .venv\\Scripts\\python.exe docs\\build\\build_docs.py --results <folder with result files> [--out docs]
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import xml.etree.ElementTree as ET
from collections import OrderedDict
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))

import mdpdf  # noqa: E402

MANUAL_TITLE = "FinE AI - Complete Project Documentation"
INTERVIEW_TITLE = "FinE AI - Interview and Presentation Pack"


# ---------------------------------------------------------------------------------------------- formatting
def n(x) -> str:
    return "-" if x is None else f"{int(x):,}"


def pct(x, d=1) -> str:
    return "-" if x is None else f"{100 * float(x):.{d}f}%"


def f(x, d=3) -> str:
    return "-" if x is None else f"{float(x):.{d}f}"


def day(s) -> str:
    return "-" if not s else str(s)[:10]


def long_date(dt: datetime) -> str:
    return f"{dt.day} {dt:%B %Y}"


def jl(v):
    if v is None or isinstance(v, (dict, list)):
        return v or {}
    try:
        return json.loads(v)
    except (TypeError, ValueError):
        return {}


def W(*mm_widths):
    return [w * mdpdf.mm for w in mm_widths]


# ---------------------------------------------------------------------------------------------- database tables
NATURE = {"genuine_public": "Genuine public", "licensed_external": "Licensed (your key)", "synthetic": "SYNTHETIC",
          "user_provided": "User-provided"}

TABLE_INFO = OrderedDict([
    ("users", ("Security", "User accounts: scrypt password hash, role, lockout state")),
    ("roles", ("Security", "Roles and their permission sets")),
    ("audit_events", ("Security", "Append-only audit trail of logins, changes and decisions")),
    ("app_settings", ("Platform", "Configurable settings such as benchmark and thresholds")),
    ("data_sources", ("Data", "Source registry: provenance, licence, health, last refresh")),
    ("dataset_versions", ("Data", "Versions and checksums of loaded datasets")),
    ("ingestion_jobs", ("Data", "Every load or refresh with its data-quality report")),
    ("assets", ("Market", "Instruments and their provider mapping")),
    ("price_bars", ("Market", "Daily OHLCV prices")),
    ("macro_series", ("Market", "Economic series metadata")),
    ("macro_observations", ("Market", "Economic observations")),
    ("companies", ("Market", "SEC-registered companies")),
    ("company_facts", ("Market", "XBRL financial statement facts")),
    ("strategies", ("Research", "Strategy configurations saved by users")),
    ("backtest_runs", ("Research", "Backtest settings, metrics, equity curve, assumptions")),
    ("backtest_trades", ("Research", "Simulated trades of each backtest")),
    ("portfolios", ("Portfolio", "Model and paper-trading portfolios")),
    ("portfolio_trades", ("Portfolio", "Recorded and simulated (paper) trades")),
    ("portfolio_holdings", ("Portfolio", "Positions recomputed from trades (average cost)")),
    ("risk_reports", ("Risk", "Stored VaR / Expected Shortfall reports")),
    ("stress_test_runs", ("Risk", "Stress-test results")),
    ("credit_exposures", ("Risk", "Scored credit exposures: PD, LGD, EAD, ECL, grade")),
    ("model_versions", ("Machine learning", "Model registry: metrics, baselines, provenance, limitations")),
    ("predictions", ("Machine learning", "Stored predictions and realised outcomes")),
    ("customers", ("Financial crime", "Customers with KYC profile and risk score")),
    ("accounts", ("Financial crime", "Customer accounts")),
    ("transactions", ("Financial crime", "Transactions with labels and provenance")),
    ("detection_runs", ("Financial crime", "Fraud / AML run parameters, statistics and evaluation")),
    ("fraud_alerts", ("Financial crime", "Fraud alerts with indicators and analyst status")),
    ("aml_alerts", ("Financial crime", "AML alerts with typology evidence")),
    ("watchlist_entries", ("Financial crime", "OFAC SDN entries with aliases and normalised names")),
    ("screening_results", ("Financial crime", "Name-screening outcomes")),
    ("investigation_cases", ("Cases", "Investigation cases")),
    ("case_notes", ("Cases", "Analyst notes")),
    ("case_links", ("Cases", "Alerts, transactions and customers linked to a case")),
    ("case_events", ("Cases", "Case history: status changes and decisions")),
    ("ai_conversations", ("AI Copilot", "Copilot conversations")),
    ("ai_conversation_messages", ("AI Copilot", "Messages with tool calls and citations")),
    ("report_artifacts", ("Reports", "Generated report files and metadata")),
])


def connect(db_path: Path) -> sqlite3.Connection:
    if not db_path.exists():
        raise SystemExit(f"Database not found: {db_path} - run setup.bat first.")
    return sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)


def t_sources(c) -> dict:
    rows = [["Source", "Nature", "Access", "Status in reference build", "Records"]]
    for key, name, nature, access, status, err, count, requires_key in c.execute(
            "select key, name, data_nature, access_method, last_status, last_error, record_count, requires_key "
            "from data_sources order by id"):
        if status == "success":
            st = "loaded"
        elif status == "failed":
            st = "failed - " + (err or "")[:70]
        elif status:
            st = status
        elif key in ("tiingo", "alphavantage"):
            st = "not used (needs your API key)"
        elif key == "openml_creditcard":
            st = "available on request (151 MB download)"
        elif key == "synthetic_market":
            st = "not needed (real prices loaded)"
        elif key in ("ibm_amlworld", "paysim"):
            st = "manual import (not loaded)"
        elif key.startswith("user_"):
            st = "none uploaded"
        else:
            st = "not run"
        rows.append([name, NATURE.get(nature, nature), access or "-", st, n(count)])
    return {"rows": rows, "widths": W(50, 24, 42, 42, 16), "font": 7.2}


def t_assets(c) -> dict:
    rows = [["Symbol", "Instrument", "Class", "Source", "Price fields", "Daily bars", "First date", "Last date"]]
    for sym, name, cls, src, ptype, cnt, d0, d1 in c.execute(
            "select a.symbol, a.name, a.asset_class, d.name, a.price_type, count(p.id), min(p.date), max(p.date) "
            "from assets a left join data_sources d on d.id = a.source_id left join price_bars p on p.asset_id = a.id "
            "group by a.id order by a.id"):
        rows.append([sym, name, cls, src or "-", "OHLCV" if ptype == "ohlcv" else "close only", n(cnt) if cnt else "not loaded",
                     day(d0), day(d1)])
    return {"rows": rows, "widths": W(16, 38, 18, 36, 16, 16, 17, 17), "font": 7.2}


def t_macro(c) -> dict:
    rows = [["Code", "Series", "Source", "Frequency", "Observations", "Last date", "Last value"]]
    q = ("select s.id, s.code, s.title, s.units, s.frequency, d.name from macro_series s "
         "join data_sources d on d.id = s.source_id order by s.id")
    for sid, code, title, units, freq, src in c.execute(q).fetchall():
        cnt, last = c.execute("select count(*), max(date) from macro_observations where series_id = ?", (sid,)).fetchone()
        val = c.execute("select value from macro_observations where series_id = ? and date = ?", (sid, last)).fetchone()
        shown = "-" if not val else (f"{val[0]:,.0f}" if abs(val[0]) >= 1000 else f"{val[0]:,.4g}")
        rows.append([code, title, src, freq, n(cnt), day(last), f"{shown} {units or ''}".strip()])
    return {"rows": rows, "widths": W(26, 52, 28, 15, 17, 16, 20), "font": 7}


def _model_assessment(task, m, b):
    """Return (result, baseline, assessment) strings computed from stored metrics."""
    if task == "return_forecast":
        res = f"MAE {f(m.get('mae'), 4)}, RMSE {f(m.get('rmse'), 4)}, direction {pct(m.get('directional_accuracy'))}"
        base = "; ".join(f"{k.replace('_', ' ')}: MAE {f(v.get('mae'), 4)}" for k, v in b.items() if isinstance(v, dict))
        best = min(((v.get("mae"), k) for k, v in b.items() if isinstance(v, dict) and v.get("mae") is not None), default=None)
        verdict = ("Beats every baseline on MAE" if best and m.get("mae") is not None and m["mae"] < best[0]
                   else f"Does not beat the {best[1].replace('_', ' ')} baseline" if best else "No baseline stored")
        return res, base, verdict
    if task == "volatility_forecast":
        res = f"MAE {f(m.get('mae'), 4)}, RMSE {f(m.get('rmse'), 4)}, QLIKE {f(m.get('qlike'))}"
        base = "; ".join(f"{k.replace('_', ' ')}: MAE {f(v.get('mae'), 4)}, QLIKE {f(v.get('qlike'))}" for k, v in b.items()
                         if isinstance(v, dict))
        keys = [k for k in ("mae", "rmse", "qlike") if m.get(k) is not None]
        beats = all(m[k] < v.get(k, float("inf")) for k in keys for v in b.values() if isinstance(v, dict))
        return res, base, "Beats both baselines on MAE, RMSE and QLIKE" if beats else "Does not beat every baseline"
    if task == "trend_classification":
        maj = (b.get("always_majority_class") or {}).get("accuracy")
        res = f"ROC-AUC {f(m.get('roc_auc'))}, accuracy {pct(m.get('accuracy'))}"
        base = f"majority class: accuracy {pct(maj)}; constant probability: ROC-AUC 0.500"
        auc = m.get("roc_auc") or 0.5
        verdict = "No usable edge (ROC-AUC close to 0.5)" if auc < 0.55 else "Some ranking ability"
        if maj is not None and (m.get("accuracy") or 0) < maj:
            verdict += "; accuracy below the majority class"
        return res, base, verdict
    if task == "credit_pd":
        res = f"ROC-AUC {f(m.get('roc_auc'))}, Gini {f(m.get('gini'))}, KS {f(m.get('ks'))}"
        return res, "constant base rate: ROC-AUC 0.500", ("Discriminates well above chance" if (m.get("roc_auc") or 0) > 0.7
                                                          else "Weak discrimination")
    if task == "fraud_classification":
        prior = (b.get("constant_prior") or {}).get("pr_auc")
        res = (f"PR-AUC {f(m.get('pr_auc'))}, precision {pct(m.get('precision'))}, recall {pct(m.get('recall'))} "
               f"({n(m.get('positives'))} frauds in test window)")
        return res, f"no-skill PR-AUC {f(prior, 4)}", "Strong on SYNTHETIC typologies - optimistic for real data"
    if task == "anomaly_detection":
        res = f"ROC-AUC vs labels {f(m.get('roc_auc_vs_labels'))}, precision in top 1% {pct(m.get('precision_top_1pct'))}"
        return res, "random scores: ROC-AUC 0.500", "Unsupervised; ranks SYNTHETIC frauds highly"
    if task == "regime_detection":
        return f"k-means on {n(m.get('observations'))} daily observations", "-", "Descriptive (unsupervised)"
    if task == "asset_risk_clustering":
        return f"{n(m.get('assets'))} instruments clustered by risk profile", "-", "Descriptive (unsupervised)"
    return ", ".join(f"{k} {v}" for k, v in m.items() if isinstance(v, (int, float)))[:120], "-", "-"


TASK_LABEL = {"return_forecast": "Return forecast", "volatility_forecast": "Volatility forecast",
              "trend_classification": "Trend classification", "regime_detection": "Market regimes",
              "asset_risk_clustering": "Asset risk clusters", "credit_pd": "Credit default (PD)",
              "fraud_classification": "Fraud classifier", "anomaly_detection": "Transaction anomalies"}


ALGO_LABEL = {"har": "HAR", "kmeans": "k-means", "ridge": "ridge regression", "logistic": "logistic regression",
              "gradient_boosting": "gradient boosting", "random_forest": "random forest", "isolation_forest": "Isolation Forest",
              "robust_z": "robust z-score", "ewma": "EWMA"}


def model_rows(c) -> list[dict]:
    out = []
    for (mid, task, algo, backend, subject, horizon, n_test, t0, t1, metrics, baselines, prov) in c.execute(
            "select id, task, algorithm, backend, subject, horizon_days, n_test, test_start, test_end, metrics, "
            "baseline_metrics, data_provenance from model_versions where status != 'archived' order by id"):
        out.append(dict(id=mid, task=task, algo=algo, backend=backend, subject=subject, horizon=horizon, n_test=n_test,
                        t0=t0, t1=t1, m=jl(metrics), b=jl(baselines), prov=jl(prov)))
    return out


def t_models(c) -> dict:
    rows = [["Model", "Data", "Test sample", "Result (held-out test)", "Baselines", "Assessment"]]
    for r in model_rows(c):
        res, base, verdict = _model_assessment(r["task"], r["m"], r["b"])
        prov = r["prov"]
        if r["subject"] == "synthetic_aml":
            data = "SYNTHETIC labelled transactions"
        elif r["subject"] == "uci_german_credit":
            data = "Genuine: UCI German Credit"
        elif r["subject"] == "universe":
            data = "Genuine: all loaded instruments"
        else:
            data = f"Genuine: {r['subject']} ({prov.get('source', 'stored prices')})"
        h = f", {r['horizon']}-day horizon" if r["horizon"] else ""
        sample = (f"{n(r['n_test'])} obs, {day(r['t0'])} to {day(r['t1'])}" if r["t0"] else
                  f"{n(r['n_test'])} rows (30% hold-out)" if r["n_test"] else "full history")
        algo = ALGO_LABEL.get(r["algo"], r["algo"].replace("_", " "))
        rows.append([f"{TASK_LABEL.get(r['task'], r['task'])} - {algo} ({r['backend']}){h}", data,
                     sample, res, base, verdict])
    return {"rows": rows, "widths": W(31, 27, 24, 38, 33, 21), "font": 6.8}


def latest_run(c, run_type):
    row = c.execute("select stats, parameters, finished_at from detection_runs where run_type = ? and status = 'completed' "
                    "order by id desc limit 1", (run_type,)).fetchone()
    return (jl(row[0]), jl(row[1]), row[2]) if row else (None, None, None)


def t_detection(c) -> dict:
    rows = [["Run / typology", "Transactions", "Alerts", "Precision", "Recall", "Note"]]
    fs, _, _ = latest_run(c, "fraud")
    if fs:
        ev = fs.get("evaluation") or {}
        rows.append(["Fraud scoring (10 rules + anomaly + supervised model)", n(fs.get("transactions_scored")),
                     n(fs.get("alerts_created")), pct(ev.get("precision")), pct(ev.get("recall")),
                     f"ROC-AUC of scores {f(ev.get('roc_auc_of_scores'))}; SYNTHETIC labels; partly in-sample"])
    else:
        rows.append(["Fraud scoring", "-", "-", "-", "-", "no completed run in the database"])
    ams, _, _ = latest_run(c, "aml")
    if ams:
        ev = ams.get("evaluation") or {}
        rows.append(["AML monitoring (9 typology rules)", n(ams.get("transactions_monitored")), n(ams.get("alerts_created")),
                     pct(ev.get("alert_precision")), pct(ev.get("transaction_recall")),
                     f"{n(ams.get('customers_rescored'))} customers re-scored; SYNTHETIC labels"])
        for typ, v in sorted((ev.get("by_typology") or {}).items()):
            rows.append([f"   AML typology: {typ.replace('_', ' ')}", f"{n(v.get('labelled'))} labelled", "-", "-",
                         f"{pct(v.get('recall'), 0)} ({n(v.get('detected'))} found)", ""])
    else:
        rows.append(["AML monitoring", "-", "-", "-", "-", "no completed run in the database"])
    return {"rows": rows, "widths": W(58, 22, 14, 17, 24, 39), "font": 7.2}


def t_db_tables(c) -> dict:
    present = {r[0] for r in c.execute("select name from sqlite_master where type = 'table'")}
    rows = [["Table", "Domain", "Purpose", "Rows"]]
    for t, (domain, purpose) in TABLE_INFO.items():
        cnt = c.execute(f'select count(*) from "{t}"').fetchone()[0] if t in present else None
        rows.append([f"`{t}`", domain, purpose, n(cnt) if cnt is not None else "missing"])
    extra = sorted(present - set(TABLE_INFO) - {"alembic_version"} - {p for p in present if p.startswith("sqlite_")})
    note = (f"{len(TABLE_INFO)} application tables" + (f"; unexpected extra tables: {', '.join(extra)}" if extra else "") +
            ". Alembic also keeps its own one-row `alembic_version` table recording the schema revision.")
    return {"rows": rows, "widths": W(42, 26, 88, 18), "font": 7.2, "note": note}


def t_source_refs(c) -> dict:
    rows = [["Source", "Provider", "Official page", "Licence / terms (as recorded in the registry)"]]
    for name, provider, url, lic in c.execute("select name, provider, url, license from data_sources "
                                              "where url is not null and url != '' order by id"):
        rows.append([name, provider, url, lic or "-"])
    return {"rows": rows, "widths": W(36, 34, 52, 52), "font": 6.8}


# ---------------------------------------------------------------------------------------------- result files
def junit(path: Path) -> list[dict]:
    root = ET.parse(path).getroot()
    out = []
    for tc in root.iter("testcase"):
        outcome, msg = "passed", ""
        for child in tc:
            if child.tag in ("failure", "error"):
                outcome, msg = ("failed" if child.tag == "failure" else "error"), child.get("message") or ""
            elif child.tag == "skipped":
                kind = child.get("type") or ""
                outcome = "xfail" if "xfail" in kind or "xfail" in (child.get("message") or "").lower() else "skipped"
                msg = child.get("message") or ""
        out.append({"classname": tc.get("classname", ""), "name": tc.get("name", ""), "time": float(tc.get("time", 0) or 0),
                    "outcome": outcome, "message": msg})
    return out


def suite_of(classname: str) -> str:
    parts = classname.split(".")
    return "/".join(parts[:3]) + ".py" if len(parts) >= 3 else classname


def t_tests(cases: list[dict]) -> dict:
    agg: dict = OrderedDict()
    for cse in cases:
        a = agg.setdefault(suite_of(cse["classname"]), {"tests": 0, "passed": 0, "failed": 0, "error": 0, "skipped": 0,
                                                         "xfail": 0, "time": 0.0})
        a["tests"] += 1
        a[cse["outcome"]] += 1
        a["time"] += cse["time"]
    rows = [["Test file", "Tests", "Passed", "Failed", "Errors", "Skipped", "Time (s)"]]
    tot = {"tests": 0, "passed": 0, "failed": 0, "error": 0, "skipped": 0, "xfail": 0, "time": 0.0}
    for name, a in agg.items():
        rows.append([f"`{name}`", n(a["tests"]), n(a["passed"]), n(a["failed"]), n(a["error"]),
                     n(a["skipped"] + a["xfail"]), f"{a['time']:.1f}"])
        for k in tot:
            tot[k] += a[k]
    rows.append(["**Total**", f"**{n(tot['tests'])}**", f"**{n(tot['passed'])}**", f"**{n(tot['failed'])}**",
                 f"**{n(tot['error'])}**", f"**{n(tot['skipped'] + tot['xfail'])}**", f"**{tot['time']:.1f}**"])
    return {"rows": rows, "widths": W(78, 16, 16, 16, 16, 16, 16), "font": 7.4,
            "note": "Offline run. Skipped tests are the opt-in live-provider tests, which need --live and internet access."}


def t_live(cases: list[dict]) -> dict:
    rows = [["Live test (real provider)", "Result", "Time (s)", "Detail"]]
    for cse in cases:
        res = {"passed": "passed", "failed": "FAILED", "error": "ERROR", "skipped": "skipped",
               "xfail": "expected failure"}[cse["outcome"]]
        rows.append([cse["name"], res, f"{cse['time']:.1f}", (cse["message"] or "")[:110]])
    return {"rows": rows, "widths": W(55, 24, 16, 79), "font": 7.2}


COVER_GROUPS = [("app/engines/", "Analytics engines (quant, backtesting, portfolio, risk, ML, fraud, AML, screening)"),
                ("app/services/", "Services (business logic)"), ("app/routes/", "Web pages and REST API"),
                ("app/integrations/", "Data-provider integrations and dataset loaders"), ("app/models/", "Database models"),
                ("app/security/", "Security (RBAC, guards)"), ("app/reporting/", "PDF reporting"),
                ("app/utilities/", "Utilities"), ("app/cli.py", "Command-line tools (setup, refresh, backup)"),
                ("app/", "Application factory and configuration")]


def t_coverage(path: Path) -> tuple[dict, dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    agg = OrderedDict((label, [0, 0]) for _, label in COVER_GROUPS)
    for fname, info in data.get("files", {}).items():
        p = fname.replace("\\", "/")
        p = p[p.index("app/"):] if "app/" in p else p
        for prefix, label in COVER_GROUPS:
            if p.startswith(prefix):
                agg[label][0] += info["summary"]["num_statements"]
                agg[label][1] += info["summary"]["covered_lines"]
                break
    rows = [["Area", "Statements", "Executed by tests", "Coverage"]]
    for label, (st, cov) in agg.items():
        if st:
            rows.append([label, n(st), n(cov), pct(cov / st, 0)])
    tot = data.get("totals", {})
    rows.append(["**Total (app package)**", f"**{n(tot.get('num_statements'))}**", f"**{n(tot.get('covered_lines'))}**",
                 f"**{pct((tot.get('percent_covered') or 0) / 100, 1)}**"])
    note = ("Statement coverage measured with coverage.py during the offline test run. Coverage shows which lines ran, "
            "not that every behaviour is correct; the CLI's online commands are exercised by setup rather than by tests.")
    return {"rows": rows, "widths": W(98, 25, 30, 21), "font": 7.6, "note": note}, tot


def t_env(env: dict) -> dict:
    rows = [["Item", "Value"]]
    for k, label in [("python", "Python"), ("os", "Operating system"), ("cpu", "Processor"), ("logical_cpus", "Logical CPUs"),
                     ("ram_gb", "Installed RAM (GB)"), ("measured_at", "Results recorded"), ("venv", "Virtual environment")]:
        if env.get(k) is not None:
            rows.append([label, str(env[k])])
    pk = env.get("packages") or {}
    if pk:
        rows.append(["Key packages", ", ".join(f"{k} {v}" for k, v in pk.items())])
    return {"rows": rows, "widths": W(45, 129), "font": 7.6}


def t_smoke(res_dir: Path) -> dict:
    rows = [["Check", "Scope", "Result", "Details"]]

    def load(name):
        p = res_dir / name
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None

    v = load("verify.json")
    if v:
        rows.append(["Installation self-check (`manage.py verify`)", "Python, database, users, prices, transactions",
                     "passed" if v.get("exit_code") == 0 else "FAILED", "; ".join(v.get("lines", []))[:300]])
    else:
        rows.append(["Installation self-check", "-", "not run in this build", ""])
    h = load("http_smoke.json")
    if h:
        c = h.get("counts", {})
        rows.append(["HTTP smoke test (`scripts/verification/http_smoke.py`)",
                     f"{c.get('page', 0)} pages, {c.get('get', 0)} GET, {c.get('post', 0)} POST, {c.get('file', 0)} downloads",
                     "passed" if not h.get("failures") else f"{h['failures']} FAILED", f"{h.get('checks')} checks in {h.get('seconds')} s"])
    else:
        rows.append(["HTTP smoke test", "-", "not run in this build", ""])
    u = load("ui_smoke.json")
    if u:
        pages = u.get("pages", [])
        inter = sum(len(p.get("interactions", [])) for p in pages)
        charts = sum(p.get("charts") or 0 for p in pages)
        rows.append(["Browser UI smoke test (`scripts/verification/ui_smoke.py`)",
                     f"{len(pages)} pages, {inter} scripted interactions, {charts} charts rendered",
                     "passed" if not u.get("problems") else f"{u['problems']} problem(s)",
                     f"headless {u.get('browser')}; checks JavaScript errors, console errors, CSP violations, failed requests"])
    else:
        rows.append(["Browser UI smoke test", "-", "not run in this build", ""])
    return {"rows": rows, "widths": W(46, 48, 22, 58), "font": 7.4}


# ---------------------------------------------------------------------------------------------- claims check
def check_claims(c) -> list[str]:
    """Statements in docs/manual that depend on the reference build; warn if the database disagrees."""
    warn = []
    ms = {r["task"]: r for r in model_rows(c)}
    r = ms.get("return_forecast")
    if r and "Does not beat" not in _model_assessment(r["task"], r["m"], r["b"])[2]:
        warn.append("Chapter 9 says the return model does not beat the historical-mean baseline - no longer true.")
    r = ms.get("volatility_forecast")
    if r and "Beats both" not in _model_assessment(r["task"], r["m"], r["b"])[2]:
        warn.append("Chapter 9 says HAR beats both baselines on MAE, RMSE and QLIKE - no longer true.")
    r = ms.get("trend_classification")
    if r and not (0.4 < (r["m"].get("roc_auc") or 0) < 0.6):
        warn.append("Chapter 9 says the trend classifier's ROC-AUC is near 0.5 - no longer true.")
    r = ms.get("credit_pd")
    if r and not (0.74 <= (r["m"].get("roc_auc") or 0) <= 0.80 and 0.48 <= (r["m"].get("gini") or 0) <= 0.60):
        warn.append("Chapter 9 says credit ROC-AUC is about 0.77 and Gini about 0.54 - no longer true.")
    tables = {x[0] for x in c.execute("select name from sqlite_master where type='table'")} - {"alembic_version"}
    if len(tables) != 39:
        warn.append(f"The manual says 39 database tables; the database has {len(tables)}.")
    return warn


# ---------------------------------------------------------------------------------------------- build
def minutes_text(seconds: float) -> str:
    return f"{round(seconds)} seconds" if seconds < 100 else f"{seconds / 60:.1f} minutes"


def collect(db_path: Path, res_dir: Path | None) -> tuple[dict, dict, list[str]]:
    c = connect(db_path)
    tables = {"sources": t_sources(c), "assets": t_assets(c), "macro": t_macro(c), "models": t_models(c),
              "detection": t_detection(c), "db_tables": t_db_tables(c), "source_refs": t_source_refs(c)}
    texts: dict = {}
    warnings = check_claims(c)
    last = c.execute("select max(last_success_at) from data_sources where category = 'market'").fetchone()[0]
    texts["market_refresh_date"] = long_date(datetime.fromisoformat(last[:19])) if last else "[no market refresh recorded]"
    ulb_n = c.execute("select count(*), sum(label) from transactions where dataset_key = 'ulb_creditcard'").fetchone()
    if ulb_n[0]:
        texts["ulb_status"] = (f"The genuine file was downloaded, MD5-verified and ingested on the build machine: "
                               f"{ulb_n[0]:,} transactions including {int(ulb_n[1] or 0):,} labelled frauds.")
    else:
        texts["ulb_status"] = ("The loader (streaming parser, checksum-verified download and ingestion) is covered by offline "
                               "tests with a small file in the same ARFF format; the genuine 151 MB download was not "
                               "ingested on the build machine.")
    res_dir = res_dir if res_dir and res_dir.exists() else None
    env = json.loads((res_dir / "environment.json").read_text(encoding="utf-8")) if res_dir and (res_dir / "environment.json").exists() else {}
    tables["test_env"] = t_env(env) if env else None
    if res_dir and (res_dir / "junit_offline.xml").exists():
        cases = junit(res_dir / "junit_offline.xml")
        tables["tests"] = t_tests(cases)
        total = len(cases)
        passed = sum(1 for x in cases if x["outcome"] == "passed")
        failed = sum(1 for x in cases if x["outcome"] in ("failed", "error"))
        skipped = total - passed - failed
        secs = sum(x["time"] for x in cases)
        texts.update(tests_total=f"{total:,}", tests_minutes=minutes_text(secs))
        live_cases = [x for x in cases if x["classname"].endswith("test_live")]
        texts["live_total"] = str(len(live_cases)) if live_cases else "several"
        summary = (f"The offline suite ran {total:,} tests: {passed:,} passed, {failed:,} failed or errored and {skipped:,} "
                   f"were skipped (the opt-in live tests) in {minutes_text(secs)}.")
    else:
        texts.update(tests_total="[test results not available]", tests_minutes="[not measured]", live_total="several")
        summary = "The offline test suite was not run for this build of the documentation."
        warnings.append("junit_offline.xml missing - test tables will say 'not run'.")
    cov_note = ""
    if res_dir and (res_dir / "coverage.json").exists():
        tables["coverage"], tot = t_coverage(res_dir / "coverage.json")
        cov_note = f" Statement coverage of the application package was {pct((tot.get('percent_covered') or 0) / 100, 1)}."
    if res_dir and (res_dir / "junit_live.xml").exists():
        live = junit(res_dir / "junit_live.xml")
        tables["live"] = t_live(live)
        lp = sum(1 for x in live if x["outcome"] == "passed")
        summary += (f" The live-provider tests, run separately with --live, gave {lp} passed, "
                    f"{sum(1 for x in live if x['outcome'] == 'xfail')} expected failure(s) and "
                    f"{sum(1 for x in live if x['outcome'] in ('failed', 'error'))} unexpected failure(s).")
    else:
        tables["live"] = {"rows": [["Live tests", "Result"], ["All", "not run in this build"]], "font": 7.6}
    tables["smoke"] = t_smoke(res_dir) if res_dir else None
    when = env.get("measured_at") or "the build date"
    texts["results_intro"] = (f"Measured on {when} on the build machine described below. Every figure is read by the "
                              f"documentation builder from the result files written by the runs (JUnit XML, coverage JSON, "
                              f"smoke-test JSON); none is typed by hand. {summary}{cov_note} Results of a fresh extraction "
                              f"of the delivered ZIP are in FinE_AI_Verification_Report.pdf.")
    texts["build_date"] = long_date(datetime.now())
    return {k: v for k, v in tables.items() if v}, texts, warnings


def build_manual(out: Path, tables: dict, texts: dict) -> Path:
    story = []
    for md in sorted((ROOT / "docs" / "manual").glob("*.md")):
        story += mdpdf.render_markdown(md.read_text(encoding="utf-8"), ROOT / "docs", tables, texts)
        story.append(mdpdf.PageBreak())
    if story and isinstance(story[-1], mdpdf.PageBreak):
        story.pop()
    path = out / "FinE_AI_Documentation.pdf"
    mdpdf.build_pdf(path, MANUAL_TITLE, "AI-powered financial intelligence, quantitative research, risk and financial-crime platform",
                    "FinE AI - Project Documentation v1.0.0",
                    [f"**Version** 1.0.0 - generated {texts['build_date']}",
                     "**Covers** purpose, industry problems, approach, architecture, technology stack, data sources, "
                     "analytics, AI Copilot, security, installation, demonstration, deployment, testing and references.",
                     "**Data** Tables in this document are read from the reference build's database and test result files.",
                     "Research and decision-support software. Not investment, legal or compliance advice."], story)
    return path


def build_interview(out: Path, tables: dict, texts: dict) -> Path | None:
    files = sorted((ROOT / "docs" / "interview").glob("*.md"))
    if not files:
        return None
    story = []
    for md in files:
        story += mdpdf.render_markdown(md.read_text(encoding="utf-8"), ROOT / "docs", tables, texts)
        story.append(mdpdf.PageBreak())
    story.pop()
    path = out / "FinE_AI_Interview_Pack.pdf"
    mdpdf.build_pdf(path, INTERVIEW_TITLE, "Pitch, explanations, demo script, likely questions and design trade-offs",
                    "FinE AI - Interview Pack", [f"**Generated** {texts['build_date']}",
                                                 "**Use** preparation for technical interviews and project presentations.",
                                                 "Every figure quoted comes from the reference build (see the project documentation)."],
                    story)
    return path


def main() -> int:
    ap = argparse.ArgumentParser(description="Build the FinE AI documentation PDFs.")
    ap.add_argument("--db", default=str(ROOT / "instance" / "fine_ai.db"))
    ap.add_argument("--results", default=str(ROOT.parent / "verification_artifacts"),
                    help="folder containing junit_offline.xml, coverage.json, junit_live.xml, *_smoke.json, environment.json")
    ap.add_argument("--out", default=str(ROOT / "docs"))
    ap.add_argument("--only", choices=["manual", "interview"], default=None)
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    tables, texts, warnings = collect(Path(args.db), Path(args.results))
    for w in warnings:
        print("WARNING:", w)
    if args.only in (None, "manual"):
        print("written:", build_manual(out, tables, texts))
    if args.only in (None, "interview"):
        p = build_interview(out, tables, texts)
        print("written:", p if p else "(no docs/interview/*.md - interview pack skipped)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
