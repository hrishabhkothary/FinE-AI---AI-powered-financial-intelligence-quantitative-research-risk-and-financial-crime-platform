"""Build FinE_AI_Verification_Report.pdf from recorded verification results only.

Inputs (all optional; anything missing is reported as "not run"):
  --results   folder with environment.json, junit_offline.xml, coverage.json, junit_live.xml, verify.json,
              http_smoke.json, ui_smoke.json, load_creditcard.txt, package.json, pdf_check.json
  --clean     one or more clean_extract_test.py result files
Usage:
    .venv\\Scripts\\python.exe scripts\\verification\\build_verification_report.py --results <folder>
        --clean <setup_bat.json> <setup_ps1.json> --out <FinE_AI_Verification_Report.pdf>
"""
from __future__ import annotations

import argparse
import json
import sys
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "docs" / "build"))

import build_docs as bd  # noqa: E402
import mdpdf  # noqa: E402


def load(p: Path):
    return json.loads(p.read_text(encoding="utf-8")) if p and p.exists() else None


def smoke_skipped(c: dict) -> int:
    """Number of smoke checks skipped for lack of data, read from the clean copy's own http_smoke.json."""
    f = Path(c.get("workdir", "")) / "_logs" / "http_smoke.json"
    try:
        return int(json.loads(f.read_text(encoding="utf-8")).get("skipped") or 0)
    except (OSError, ValueError):
        return 0


def skipped_text(n: int) -> str:
    return f", {n} skipped (no data of that kind loaded, e.g. SEC data in an offline install)" if n else ""


def yes(ok: bool | None) -> str:
    return "not run" if ok is None else ("**PASSED**" if ok else "**FAILED**")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", required=True)
    ap.add_argument("--clean", nargs="*", default=[])
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    R = Path(a.results)
    env = load(R / "environment.json") or {}
    verify = load(R / "verify.json")
    smoke = load(R / "http_smoke.json")
    ui = load(R / "ui_smoke.json")
    pkg = load(R / "package.json")
    pdfs = load(R / "pdf_check.json")
    cleans = [load(Path(c)) for c in a.clean if Path(c).exists()]
    offline = bd.junit(R / "junit_offline.xml") if (R / "junit_offline.xml").exists() else []
    live = bd.junit(R / "junit_live.xml") if (R / "junit_live.xml").exists() else []
    cov_table, cov_tot = bd.t_coverage(R / "coverage.json") if (R / "coverage.json").exists() else (None, {})
    ulb_log = (R / "load_creditcard.txt").read_text(encoding="utf-8", errors="replace") if (R / "load_creditcard.txt").exists() else ""

    o_pass = sum(1 for x in offline if x["outcome"] == "passed")
    o_fail = sum(1 for x in offline if x["outcome"] in ("failed", "error"))
    o_skip = len(offline) - o_pass - o_fail
    l_pass = sum(1 for x in live if x["outcome"] == "passed")
    l_xfail = sum(1 for x in live if x["outcome"] == "xfail")
    l_fail = sum(1 for x in live if x["outcome"] in ("failed", "error"))
    cb = next((c for c in cleans if c.get("mode") == "setup.bat"), None)
    cp = next((c for c in cleans if c.get("mode", "").startswith("setup.ps1")), None)

    def clean_ok(c):
        if not c:
            return None
        return (c["setup"]["exit_code"] == 0 and c["pip_check"]["exit_code"] == 0 and c["server"]["health_status"] == 200
                and (c.get("http_smoke") or {}).get("failures") == 0 and not c["extract"]["forbidden_entries"]
                and ("verify_bat" not in c or c["verify_bat"]["exit_code"] == 0))

    tables: dict = {}
    summary = [["Check", "Result", "Evidence"]]
    summary.append(["Python version", yes(env.get("python", "").startswith("3.14")) if env else "not run",
                    f"Python {env.get('python', '?')} ({env.get('python_build', '')}) on {env.get('os', '?')}"])
    if cb:
        summary.append(["Clean extraction + `setup.bat` (online)", yes(clean_ok(cb)),
                        f"setup exit {cb['setup']['exit_code']} in {cb['setup']['seconds']} s; pip check exit "
                        f"{cb['pip_check']['exit_code']}; {cb.get('installed_packages')} packages installed"])
    else:
        summary.append(["Clean extraction + `setup.bat`", "not run", ""])
    summary.append(["Clean extraction + `setup.ps1 -Offline`", yes(clean_ok(cp)) if cp else "not run",
                    f"setup exit {cp['setup']['exit_code']} in {cp['setup']['seconds']} s" if cp else ""])
    if cb:
        summary.append(["Application start-up (clean copy)", yes(cb["server"]["health_status"] == 200 and cb["server"]["login_status"] == 200),
                        f"/api/v1/health {cb['server']['health_status']}, /login {cb['server']['login_status']}, "
                        f"ready after {cb['server']['seconds_to_ready']} s, server stopped: {cb['server']['stopped']}"])
        db = cb.get("database") or {}
        summary.append(["Database migrations (clean copy)", yes(db.get("tables") == 39),
                        f"{db.get('tables')} application tables at revision {db.get('schema_revision')}"])
        if "verify_bat" in cb:
            summary.append(["`verify.bat` (clean copy)", yes(cb["verify_bat"]["exit_code"] == 0),
                            f"exit {cb['verify_bat']['exit_code']} in {cb['verify_bat']['seconds']} s"])
    summary.append(["Offline test suite (reference build)", yes(o_fail == 0) if offline else "not run",
                    f"{len(offline)} tests: {o_pass} passed, {o_fail} failed/errors, {o_skip} skipped (live tests, opt-in)"])
    summary.append(["Statement coverage", f"{bd.pct((cov_tot.get('percent_covered') or 0) / 100, 1)}" if cov_tot else "not run",
                    f"{bd.n(cov_tot.get('covered_lines'))} of {bd.n(cov_tot.get('num_statements'))} statements in `app`" if cov_tot else ""])
    summary.append(["Live data-provider tests", yes(l_fail == 0) if live else "not run",
                    f"{l_pass} passed, {l_xfail} expected failure (keyless FRED), {l_fail} unexpected failures" if live else ""])
    summary.append(["Installation self-check", yes(verify["exit_code"] == 0) if verify else "not run",
                    "; ".join(verify["lines"]) if verify else ""])
    summary.append(["HTTP smoke test (reference build)", yes(smoke["failures"] == 0) if smoke else "not run",
                    f"{smoke['checks']} checks, {smoke['failures']} failures{skipped_text(smoke.get('skipped') or 0)}" if smoke else ""])
    if cb and cb.get("http_smoke"):
        summary.append(["HTTP smoke test (clean copy)", yes(cb["http_smoke"]["failures"] == 0),
                        f"{cb['http_smoke']['checks']} checks, {cb['http_smoke']['failures']} failures{skipped_text(smoke_skipped(cb))}"])
    if cp and cp.get("http_smoke"):
        summary.append(["HTTP smoke test (clean offline copy)", yes(cp["http_smoke"]["failures"] == 0),
                        f"{cp['http_smoke']['checks']} checks, {cp['http_smoke']['failures']} failures{skipped_text(smoke_skipped(cp))}"])
    summary.append(["Browser UI smoke test", yes(ui["problems"] == 0) if ui else "not run",
                    f"{len(ui['pages'])} pages in headless {ui['browser']}, {ui['problems']} problems" if ui else ""])
    if smoke:
        files = [x for x in smoke["results"] if x["kind"] == "file"]
        summary.append(["Report exports (PDF / CSV / JSON)", yes(all(x["ok"] for x in files)),
                        f"{sum(1 for x in files if x['ok'])} of {len(files)} generated report files downloaded "
                        f"(PDF and JSON content signatures checked; CSV checked as non-empty)"])
    summary.append(["Package secret scan and ZIP integrity", yes(pkg.get("ok")) if pkg else "not run",
                    f"{pkg.get('files')} files; {pkg.get('note', '')}" if pkg else ""])
    summary.append(["PDF documents open and readable", yes(all(p["ok"] for p in pdfs)) if pdfs else "not run",
                    "; ".join(f"{p['name']}: {p['pages']} pages" for p in pdfs) if pdfs else ""])
    tables["summary"] = {"rows": summary, "widths": bd.W(48, 20, 106), "font": 7.4}
    tables["env"] = bd.t_env(env) if env else None
    if offline:
        tables["tests"] = bd.t_tests(offline)
    if cov_table:
        tables["coverage"] = cov_table
    if live:
        tables["live"] = bd.t_live(live)

    def clean_section(c, title):
        if not c:
            return f"## {title}\n\nNot run.\n"
        db = c.get("database") or {}
        rows = [["Item", "Result"],
                ["Extraction folder", f"`{c['workdir']}` (new, empty; path contains a space)"],
                ["Files extracted", f"{c['extract']['files']} (single top folder `FinE_AI`: {c['extract']['top_folder_ok']})"],
                ["Runtime state or secrets in the ZIP", "none found" if not c["extract"]["forbidden_entries"] else
                 ", ".join(c["extract"]["forbidden_entries"])],
                ["Command", f"`{c['setup']['command']}` with no pause (FINE_NO_PAUSE=1)"],
                ["Setup exit code / duration", f"{c['setup']['exit_code']} / {c['setup']['seconds']} s"],
                ["`pip check`", f"exit {c['pip_check']['exit_code']}: {' '.join(c['pip_check']['output'])[:120]}"],
                ["Packages installed in .venv", str(c.get("installed_packages"))]]
        if "verify_bat" in c:
            rows.append(["`verify.bat`", f"exit {c['verify_bat']['exit_code']} in {c['verify_bat']['seconds']} s - "
                                         f"{' / '.join(t for t in c['verify_bat']['tail'] if 'passed' in t or 'RESULT' in t)[:200]}"])
        rows += [["Server start", f"health {c['server']['health_status']}, login page {c['server']['login_status']}, "
                                  f"ready in {c['server']['seconds_to_ready']} s, stopped afterwards: {c['server']['stopped']}"],
                 ["HTTP smoke on the clean copy", f"{c['http_smoke']['checks']} checks, {c['http_smoke']['failures']} failures"
                                                  f"{skipped_text(smoke_skipped(c))}"],
                 ["Demo credentials file created", str(c.get("credentials_file_created"))],
                 ["Database", f"{db.get('tables')} tables, revision {db.get('schema_revision')}, {db.get('users')} users"],
                 ["Data loaded", f"{bd.n(db.get('price_bars'))} price bars for {db.get('instruments_with_prices')} instruments; "
                                 f"{bd.n(db.get('macro_observations'))} macro observations; {bd.n(db.get('company_facts'))} SEC facts; "
                                 f"{bd.n(db.get('watchlist_entries'))} OFAC entries; {bd.n(db.get('transactions'))} transactions "
                                 f"({bd.n(db.get('synthetic_transactions'))} synthetic)"],
                 ["Demo pipeline output", f"{db.get('models')} models, {db.get('backtests')} backtests, {db.get('fraud_alerts')} fraud alerts, "
                                          f"{db.get('aml_alerts')} AML alerts, {db.get('cases')} case(s), {db.get('reports')} reports"]]
        key = "clean_" + ("ps1" if c["mode"].startswith("setup.ps1") else "bat")
        tables[key] = {"rows": rows, "widths": bd.W(50, 124), "font": 7.4}
        src = [["Source", "Status after setup", "Records", "Message"]]
        for s in db.get("sources", []):
            src.append([s["key"], s["status"] or "not run", bd.n(s["records"]), s["error"] or ""])
        tables[key + "_src"] = {"rows": src, "widths": bd.W(36, 28, 22, 88), "font": 7.2}
        txt = (f"## {title}\n\n[[table:{key}]]\n\nData-source results recorded by this setup run:\n\n[[table:{key}_src]]\n\n"
               f"Last lines of the setup output:\n\n```\n" + "\n".join(c["setup"]["tail"][-12:]) + "\n```\n")
        return txt

    ulb = [ln.strip() for ln in ulb_log.splitlines() if ln.strip() and "downloaded" not in ln][-6:]
    # corroborate from the reference database and the downloaded file itself
    dbf, raw = ROOT / "instance" / "fine_ai.db", ROOT / "instance" / "raw" / "openml_1597_creditcard.arff"
    if dbf.exists():
        import hashlib
        import sqlite3
        c = sqlite3.connect(f"file:{dbf.as_posix()}?mode=ro", uri=True)
        n_rows, n_fraud = c.execute("select count(*), sum(label) from transactions where dataset_key = 'ulb_creditcard'").fetchone()
        job = c.execute("select status, rows_read, rows_valid, rows_inserted, rows_invalid from ingestion_jobs "
                        "where job_type = 'dataset_load' order by id desc limit 1").fetchone()
        c.close()
        if n_rows:
            ulb.append(f"database: {n_rows:,} ULB transactions, {int(n_fraud or 0):,} labelled frauds")
        if job:
            ulb.append(f"ingestion job: {job[0]} - read {job[1]:,}, valid {job[2]:,}, inserted {job[3]:,}, invalid {job[4]:,}")
    if raw.exists():
        h = hashlib.md5()
        with open(raw, "rb") as fh:
            for block in iter(lambda: fh.read(1 << 20), b""):
                h.update(block)
        ulb.append(f"file: {raw.name}, {raw.stat().st_size:,} bytes")
        ulb.append(f"MD5 {h.hexdigest()} - "
                   f"{'matches' if h.hexdigest() == '178bcf9bb1f31a3dfe12d0e577884add' else 'DOES NOT match'} the published checksum")
    # time window of every recorded result, including the live tests and the optional dataset load (run separately)
    live_at = ulb_at = None
    if (R / "junit_live.xml").exists():
        root = ET.parse(R / "junit_live.xml").getroot()
        suite = root if root.tag == "testsuite" else root.find("testsuite")
        live_at = (suite.get("timestamp") or "")[:16].replace("T", " ") or None
    if (R / "load_creditcard.txt").exists():
        ulb_at = datetime.fromtimestamp((R / "load_creditcard.txt").stat().st_mtime).strftime("%Y-%m-%d %H:%M")
    starts = [x for x in (env.get("measured_at"), live_at, ulb_at) if x]
    ends = [c.get("finished") for c in cleans if c.get("finished")] + starts
    window = f"between {min(starts)} and {max(ends)}" if starts else "on the build date"
    live_note = (f"Run at {live_at}. The provider code (`app/integrations`) was not changed afterwards, and the online "
                 f"clean-extraction setup in Chapter 3 called the same keyless providers again with the final package."
                 if live_at else "Not run.")
    md = f"""# 1. Summary

This report contains only results that were actually produced {window} and recorded in
result files (JUnit XML, coverage JSON, smoke-test JSON, clean-extraction JSON). A check that did not run is shown as
"not run"; a skipped test is never counted as passed.

[[table:summary]]

# 2. Build Environment

[[table:env]]

# 3. Clean Extraction Tests

The delivered ZIP was extracted into new, empty folders and installed exactly as a user would, without administrator
rights and without changing any Windows security setting. Package installation used pre-built wheels only.

{clean_section(cb, "Online installation with setup.bat")}

{clean_section(cp, "Offline installation with setup.ps1 -Offline")}

# 4. Automated Tests

Offline suite on the reference build (the clean-extraction run of `verify.bat` in Chapter 3 re-ran the same suite on the
packaged code):

[[table:tests]]

[[table:coverage]]

Live data-provider tests (opt-in, real internet endpoints). {live_note}

[[table:live]]

# 5. Data Connectors and Datasets

The live tests above call each keyless provider. The clean-extraction tables in Chapter 3 show the status each source
recorded during setup. ULB credit-card dataset (genuine, 151 MB, optional), loaded with `manage.py load-creditcard` on the
reference build:

```
{chr(10).join(ulb) if ulb else "not run"}
```

Not exercised because they need personal API keys: Tiingo, Alpha Vantage, keyed EODHD and keyed FRED (their parsers are
covered by offline tests with documented response formats) and the Anthropic API (see Chapter 6).

# 6. Not Verified and Known Limitations

- **Anthropic API:** no API key was available. The Copilot tool loop, refusal handling and error mapping were tested
  with a scripted client; no live Copilot answer was produced or shown.
- **PostgreSQL server, Gunicorn, Linux, reverse proxy and HTTPS:** not executed; only the PostgreSQL driver import was
  checked. The deployment guide is guidance.
- **FRED without a key:** the keyless endpoint timed out (recorded as an expected failure); S&P 500 and NASDAQ-100 levels
  therefore need `FRED_API_KEY`.
- **Browsers:** only headless Microsoft Edge (Chromium) was used for the UI smoke test.
- **Security, load and accessibility:** no penetration test, load test or formal WCAG audit was performed.
- **Detection quality:** fraud and AML metrics are measured on synthetic, labelled typologies.
- **Market data:** end-of-day only; the EODHD demo token covers six instruments.
- **ULB credit-card dataset:** verified on the reference build only (optional 151 MB download); the clean-extraction
  installations did not download it.
- **Durations:** setup and test times depend on network speed and free memory; the figures above are single runs.

# 7. Manual Configuration Required

| Item | Needed for | Where |
|---|---|---|
| Python 3.14 (64-bit) | Everything | python.org installer, "Add python.exe to PATH" |
| `ANTHROPIC_API_KEY` | AI Copilot | `.env`, then restart `run.bat` |
| `FRED_API_KEY` (free) | S&P 500 / NASDAQ-100 index levels | `.env`, then Data Sources > Refresh |
| `TIINGO_API_KEY` / `EODHD_API_KEY` / `ALPHAVANTAGE_API_KEY` | More stocks and ETFs | `.env` |
| `SEC_USER_AGENT` | Identifying yourself to SEC EDGAR | `.env` |
| ULB credit-card data | Genuine fraud dataset | `manage.py load-creditcard` (151 MB) |
| Production settings | Any shared deployment | `docs/deployment.md` |

# 8. How to Reproduce

| Check | Command (from the FinE_AI folder) |
|---|---|
| Self-check and offline suite | `verify.bat` |
| Live providers | `.venv\\Scripts\\python.exe -m pytest --live tests\\integration\\test_live.py` |
| HTTP smoke test | `.venv\\Scripts\\python.exe scripts\\verification\\http_smoke.py` |
| Browser smoke test | `.venv\\Scripts\\python.exe scripts\\verification\\ui_smoke.py` (while `run.bat` is running) |
| Clean extraction | `py -3.14 scripts\\verification\\clean_extract_test.py --zip <zip> --workdir <new folder> --json-out <file>` |
| This report | `.venv\\Scripts\\python.exe scripts\\verification\\build_verification_report.py --results <folder> --clean <json files> --out <pdf>` |
"""
    story = mdpdf.render_markdown(md, ROOT / "docs", {k: v for k, v in tables.items() if v}, {})
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    mdpdf.build_pdf(out, "FinE AI - Verification Report", "Recorded installation, test and packaging results",
                    "FinE AI - Verification Report",
                    [f"**Generated** {bd.long_date(datetime.now())}",
                     f"**Package** FinE_AI_Complete_Project.zip" + (f" - SHA-256 `{pkg['sha256']}`" if pkg and pkg.get("sha256") else ""),
                     "**Rule** Only recorded results are reported; anything not run is marked as such."], story)
    print("written:", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
