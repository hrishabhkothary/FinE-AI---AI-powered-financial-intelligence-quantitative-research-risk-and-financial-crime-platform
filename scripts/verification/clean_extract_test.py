"""Clean-extraction test: unpack the release ZIP into an empty folder and install and run it as a user would.

Steps (each result is recorded, nothing is assumed):
  1. extract the ZIP and check that no runtime state or secrets are inside (.venv, instance, .env, databases);
  2. run setup.bat (or, with --ps1-offline, `powershell -ExecutionPolicy Bypass -File setup.ps1 -Offline`);
  3. `pip check` inside the new virtual environment;
  4. verify.bat (self-check + offline tests) unless --skip-verify;
  5. start the server on a free port, request /api/v1/health and /login, then stop it;
  6. run scripts/verification/http_smoke.py on the extracted copy;
  7. read facts from the new database (tables, schema revision, sources, row counts).

Usage:
    python scripts\\verification\\clean_extract_test.py --zip <FinE_AI_Complete_Project.zip> --workdir <new folder>
           --json-out <results.json> [--ps1-offline] [--skip-verify] [--port 5077]
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path


def run(cmd, cwd: Path, log: Path, env: dict, timeout: int = 3600) -> tuple[int, float]:
    t0 = time.time()
    with open(log, "w", encoding="utf-8", errors="replace") as fh:
        p = subprocess.run(cmd, cwd=str(cwd), env=env, stdout=fh, stderr=subprocess.STDOUT, timeout=timeout,
                           stdin=subprocess.DEVNULL)
    return p.returncode, round(time.time() - t0, 1)


def tail(path: Path, n: int = 12) -> list[str]:
    return [ln.rstrip() for ln in path.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()][-n:]


def http_get(url: str) -> tuple[int | None, str]:
    try:
        with urllib.request.urlopen(url, timeout=10) as r:
            return r.status, r.read(400).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, ""
    except OSError as e:
        return None, str(e)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--zip", required=True)
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--json-out", required=True)
    ap.add_argument("--ps1-offline", action="store_true")
    ap.add_argument("--skip-verify", action="store_true")
    ap.add_argument("--port", type=int, default=5077)
    a = ap.parse_args()

    work = Path(a.workdir)
    if work.exists() and any(work.iterdir()):
        raise SystemExit(f"{work} is not empty - use a new folder.")
    work.mkdir(parents=True, exist_ok=True)
    res: dict = {"zip": str(Path(a.zip).name), "workdir": str(work), "mode": "setup.ps1 -Offline" if a.ps1_offline else "setup.bat",
                 "started": time.strftime("%Y-%m-%d %H:%M")}

    with zipfile.ZipFile(a.zip) as z:
        names = z.namelist()
        z.extractall(work)
    root = work / "FinE_AI"
    forbidden = [n for n in names if any(seg in n.split("/") for seg in (".venv", "instance", "__pycache__"))
                 or n.endswith((".env", ".db", ".db-wal", ".pyc", ".coverage"))]
    res["extract"] = {"files": len(names), "top_folder_ok": all(n.startswith("FinE_AI/") for n in names),
                      "forbidden_entries": forbidden[:20], "has_pdf_manual": "FinE_AI/docs/FinE_AI_Documentation.pdf" in names}

    env = dict(os.environ, FINE_NO_PAUSE="1", PYTHONIOENCODING="utf-8")
    for k in ("VIRTUAL_ENV", "PYTHONHOME", "PYTHONPATH", "__PYVENV_LAUNCHER__", "FINE_ENV", "DATABASE_URL", "SECRET_KEY",
              "COVERAGE_FILE", "SERVER_PORT"):
        env.pop(k, None)
    logs = work / "_logs"
    logs.mkdir(exist_ok=True)

    if a.ps1_offline:
        cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(root / "setup.ps1"), "-Offline"]
    else:
        cmd = ["cmd", "/c", str(root / "setup.bat")]
    code, secs = run(cmd, root, logs / "setup.log", env)
    res["setup"] = {"command": ("powershell -ExecutionPolicy Bypass -File setup.ps1 -Offline" if a.ps1_offline
                                else "cmd /c setup.bat"), "exit_code": code,
                    "seconds": secs, "tail": tail(logs / "setup.log", 25)}
    vpy = root / ".venv" / "Scripts" / "python.exe"
    if not vpy.exists():
        res["fatal"] = "virtual environment was not created"
        Path(a.json_out).write_text(json.dumps(res, indent=2), encoding="utf-8")
        return 1

    code, secs = run([str(vpy), "-m", "pip", "check"], root, logs / "pip_check.log", env)
    res["pip_check"] = {"exit_code": code, "output": tail(logs / "pip_check.log", 5)}
    code, secs = run([str(vpy), "-m", "pip", "list", "--format=freeze"], root, logs / "pip_list.log", env)
    res["installed_packages"] = len([ln for ln in tail(logs / "pip_list.log", 500) if "==" in ln])

    if not a.skip_verify:
        code, secs = run(["cmd", "/c", str(root / "verify.bat")], root, logs / "verify.log", env)
        res["verify_bat"] = {"exit_code": code, "seconds": secs, "tail": tail(logs / "verify.log", 14)}

    senv = dict(env, SERVER_PORT=str(a.port))
    out = open(logs / "server.log", "w", encoding="utf-8", errors="replace")
    srv = subprocess.Popen([str(vpy), "serve.py"], cwd=str(root), env=senv, stdout=out, stderr=subprocess.STDOUT,
                           stdin=subprocess.DEVNULL)
    t0, health = time.time(), (None, "")
    while time.time() - t0 < 90:
        health = http_get(f"http://127.0.0.1:{a.port}/api/v1/health")
        if health[0] == 200:
            break
        time.sleep(1.5)
    login = http_get(f"http://127.0.0.1:{a.port}/login")
    srv.terminate()
    try:
        srv.wait(15)
    except subprocess.TimeoutExpired:
        srv.kill()
    out.close()
    res["server"] = {"health_status": health[0], "health_body": health[1][:200], "login_status": login[0],
                     "seconds_to_ready": round(time.time() - t0, 1), "stopped": srv.poll() is not None}

    code, secs = run([str(vpy), "scripts/verification/http_smoke.py", "--json-out", str(logs / "http_smoke.json")],
                     root, logs / "http_smoke.log", env)
    smoke = json.loads((logs / "http_smoke.json").read_text(encoding="utf-8")) if (logs / "http_smoke.json").exists() else {}
    res["http_smoke"] = {"exit_code": code, "checks": smoke.get("checks"), "failures": smoke.get("failures"),
                         "counts": smoke.get("counts"), "failed": [x for x in smoke.get("results", []) if not x["ok"]][:10]}

    dbf = root / "instance" / "fine_ai.db"
    if dbf.exists():
        c = sqlite3.connect(f"file:{dbf.as_posix()}?mode=ro", uri=True)
        tables = [r[0] for r in c.execute("select name from sqlite_master where type='table'")]
        q = lambda sql: c.execute(sql).fetchone()[0]  # noqa: E731
        res["database"] = {
            "tables": len([t for t in tables if t != "alembic_version"]),
            "schema_revision": q("select version_num from alembic_version"),
            "users": q("select count(*) from users"), "instruments_with_prices": q("select count(distinct asset_id) from price_bars"),
            "price_bars": q("select count(*) from price_bars"), "macro_observations": q("select count(*) from macro_observations"),
            "transactions": q("select count(*) from transactions"), "synthetic_transactions": q("select count(*) from transactions where is_synthetic = 1"),
            "watchlist_entries": q("select count(*) from watchlist_entries"), "company_facts": q("select count(*) from company_facts"),
            "models": q("select count(*) from model_versions"), "backtests": q("select count(*) from backtest_runs"),
            "fraud_alerts": q("select count(*) from fraud_alerts"), "aml_alerts": q("select count(*) from aml_alerts"),
            "cases": q("select count(*) from investigation_cases"), "reports": q("select count(*) from report_artifacts"),
            "sources": [{"key": k, "status": s, "records": n, "error": (e or "")[:120]} for k, s, n, e in
                        c.execute("select key, last_status, record_count, last_error from data_sources order by id")],
        }
        c.close()
    res["credentials_file_created"] = (root / "instance" / "DEMO_CREDENTIALS.txt").exists()
    res["finished"] = time.strftime("%Y-%m-%d %H:%M")
    Path(a.json_out).write_text(json.dumps(res, indent=2), encoding="utf-8")
    ok = (res["setup"]["exit_code"] == 0 and res["pip_check"]["exit_code"] == 0 and res["server"]["health_status"] == 200
          and res["http_smoke"]["failures"] == 0 and not res["extract"]["forbidden_entries"]
          and (a.skip_verify or res["verify_bat"]["exit_code"] == 0))
    print(json.dumps({k: v for k, v in res.items() if k not in ("database",)}, indent=2)[:4000])
    print("CLEAN EXTRACTION TEST:", "PASSED" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
