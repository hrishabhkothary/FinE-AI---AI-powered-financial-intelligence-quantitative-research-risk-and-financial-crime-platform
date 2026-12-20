# FinE AI - Quick Start (Windows)

No administrator rights, Docker, WSL or GPU needed. Nothing here changes Windows security settings.

## 1. Requirements

- Windows 10 or 11, 64-bit; about 1.5 GB free disk space; internet access for setup.
- **Python 3.14** (verified with 3.14.6). Check in PowerShell: `py -3.14 --version`.
  If missing, install it from https://www.python.org/downloads/windows/ and tick **"Add python.exe to PATH"**.

## 2. Extract

Right-click the ZIP > **Properties** > tick **Unblock** if shown > **OK**. Then right-click > **Extract All...** to a folder you own, for example `C:\Projects`. You get `C:\Projects\FinE_AI`.

## 3. Set up (once)

Double-click **`setup.bat`**. It:

1. finds Python 3.14;
2. creates a private virtual environment in `.venv` (packages never touch the rest of your system);
3. installs the exact, pre-built package versions from `requirements-core.txt`, `requirements-ml.txt` (optional) and `requirements-dev.txt`;
4. creates `.env` with a new random `SECRET_KEY`;
5. runs `python manage.py setup`: database migrations, reference data, demo accounts, bundled credit data, labelled synthetic transactions, public market and economic data, SEC fundamentals, the OFAC list and a demo pipeline (portfolios, backtests, models, fraud/AML runs, a case and a report).

It ends with **SETUP COMPLETE**. Re-running it is safe.

If SmartScreen says "Windows protected your PC", click **More info > Run anyway**, or use PowerShell:

```
.\setup.ps1
```

If PowerShell blocks scripts, run it for this one session only (no system-wide change):

```
powershell -ExecutionPolicy Bypass -File .\setup.ps1
```

Manual alternative (type in PowerShell inside the FinE_AI folder):

```
py -3.14 -m venv .venv
.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements-core.txt
.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements-ml.txt
.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements-dev.txt
.venv\Scripts\python.exe scripts\setup\create_env.py
.venv\Scripts\python.exe manage.py setup
```

No internet? `setup.bat --offline` uses only bundled and clearly labelled synthetic data (the portfolio benchmark is then the synthetic `SYN-ETF`); run `.venv\Scripts\python.exe manage.py refresh-data` later to load real data; new portfolios then use VTI as their benchmark again.

## 4. Run

Double-click **`run.bat`** (or `.\run.ps1`). The browser opens at **http://127.0.0.1:5000**. Keep the window open; press **Ctrl + C** to stop. The address is reachable only from your own computer.

## 5. Sign in

Open `instance\DEMO_CREDENTIALS.txt`. Five accounts with random passwords: `demo_admin`, `demo_research`, `demo_risk`, `demo_compliance`, `demo_viewer`. Start with `demo_admin`. Keep the file private.

## 6. Verify

Double-click **`verify.bat`**: installation self-check plus the offline test suite (about 1-2 minutes). It ends with `RESULT: all checks passed.`

## 7. Optional keys (`.env`, then restart `run.bat`)

| Setting | Unlocks |
|---|---|
| `ANTHROPIC_API_KEY` | AI Copilot (Claude; key from https://console.anthropic.com/) |
| `FRED_API_KEY` | Reliable S&P 500 / NASDAQ-100 levels (free) |
| `TIINGO_API_KEY`, `EODHD_API_KEY`, `ALPHAVANTAGE_API_KEY` | More stocks and ETFs |
| `SEC_USER_AGENT` | Identify yourself to SEC EDGAR, e.g. `Jane Doe jane@example.com` |

Optional dataset: `.venv\Scripts\python.exe manage.py load-creditcard` downloads the genuine ULB credit-card fraud data (151 MB, MD5-verified).

## Problems?

See [docs/troubleshooting.md](docs/troubleshooting.md). Most common: Python not on PATH (reinstall with the PATH box ticked), port 5000 busy (`SERVER_PORT=5050` in `.env`), or no internet during setup (re-run `setup.bat`).
