# 14. Complete Installation Guide (Windows, step by step)

This chapter assumes no programming experience. Follow the steps in order. Nothing here needs administrator rights, Docker, WSL, a GPU or changes to Windows security settings.

## What you need

| Requirement | Why | How to check |
|---|---|---|
| Windows 10 or 11 (64-bit) | FinE AI was built and tested on Windows 11 | Settings > System > About |
| Python 3.14 (verified: 3.14.6) | Runs the application | Open PowerShell and type `py -3.14 --version` |
| About 1.5 GB free disk space | Virtual environment, database and data | File Explorer > This PC |
| Internet connection for setup | Downloads Python packages and public data (an offline mode exists) | Open any website |
| 8 GB RAM | Tested on a 7.6 GB machine with under 1 GB free | Task Manager > Performance |

If Python 3.14 is missing: download the Windows installer from https://www.python.org/downloads/windows/, run it, tick **"Add python.exe to PATH"**, click **Install Now**, then close and reopen PowerShell.

## Why a virtual environment?

A virtual environment (`.venv` inside the FinE AI folder) is a private copy of Python's package folder used only by FinE AI. It keeps FinE AI's exact, verified package versions separate from anything else on your computer, needs no administrator rights, and can be deleted at any time by deleting the `.venv` folder. Setup creates it for you.

## Step 1 - Extract the ZIP

1. Right-click `FinE_AI_Complete_Project.zip` > **Properties**. If an **Unblock** checkbox appears at the bottom, tick it and click **OK**. (This tells Windows you trust this one downloaded file; it changes no system setting.)
2. Right-click the ZIP > **Extract All...**, choose a short folder such as `C:\Projects` (any folder you own works, including paths with spaces), and click **Extract**.
3. You now have `C:\Projects\FinE_AI` containing `setup.bat`, `run.bat`, `README.md` and the `app` folder.

## Step 2 - Run setup (once)

**Option A (recommended): double-click `setup.bat`.** A black window opens and shows each step. If Windows SmartScreen shows "Windows protected your PC" because the file came from the internet, click **More info > Run anyway** - or use Option B.

What `setup.bat` does, line by line:

| Step | Command it runs | Meaning |
|---|---|---|
| Go to its own folder | `cd /d "%~dp0"` | Works wherever you extracted the project. |
| Find Python 3.14 | `py -3.14 -c "import sys"` (falls back to `python`) | Stops with a clear message if Python 3.14 is missing. |
| Create the virtual environment | `py -3.14 -m venv .venv` | Creates `.venv` (skipped if it exists). |
| Update pip inside `.venv` | `.venv\Scripts\python.exe -m pip install --upgrade pip` | Only the project's own copy of pip is updated. |
| Install core packages | `.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements-core.txt` | Installs the exact verified versions; `--only-binary` means nothing is ever compiled. |
| Install optional ML packages | same with `requirements-ml.txt` | NumPy / SciPy / scikit-learn; if this fails FinE AI still works with pure-Python models. |
| Install test tools | same with `requirements-dev.txt` | pytest and coverage for `verify.bat`. |
| Check compiled components load | `python -c "import flask, sqlalchemy, reportlab, anthropic, waitress"` | Detects Windows security blocks early, with guidance. |
| Create configuration | `python scripts\setup\create_env.py` | Copies `.env.example` to `.env` with a new random `SECRET_KEY`. |
| Build database and load data | `python manage.py setup` | Applies migrations, seeds reference data, creates demo accounts, loads UCI German Credit, generates labelled synthetic transactions, refreshes market and macro data, SEC fundamentals and the OFAC list, then runs the demo pipeline (portfolios, backtests, models, detection runs, a case and a report). |

Expected duration: 3-10 minutes depending on your connection. Setup can be re-run safely; completed steps are skipped. When it finishes it prints **SETUP COMPLETE** and the location of your login details: `instance\DEMO_CREDENTIALS.txt`.

**Option B: PowerShell.** Open PowerShell in the folder (Shift + right-click in the folder > "Open PowerShell window here") and run:

```
.\setup.ps1
```

If PowerShell says running scripts is disabled for downloaded files, run it for this one session only (no system-wide change):

```
powershell -ExecutionPolicy Bypass -File .\setup.ps1
```

**Option C: manual commands** (what the scripts do, typed by hand):

```
cd C:\Projects\FinE_AI
py -3.14 -m venv .venv
.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements-core.txt
.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements-ml.txt
.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements-dev.txt
.venv\Scripts\python.exe scripts\setup\create_env.py
.venv\Scripts\python.exe manage.py setup
```

**Offline setup.** `setup.bat --offline` skips all data downloads. FinE AI then uses the bundled UCI credit data, the labelled synthetic transactions and clearly labelled synthetic price series (`SYN-*`) so every page works, with the synthetic ETF `SYN-ETF` as the portfolio benchmark; run `python manage.py refresh-data` later when online; new portfolios then use VTI as their benchmark again.

## Step 3 - Start FinE AI

Double-click **`run.bat`** (or run `.\run.ps1`). It checks the installation (`manage.py preflight` applies any pending database migrations), starts the Waitress server and opens your browser at **http://127.0.0.1:5000**. Keep the black window open while you use FinE AI; press **Ctrl + C** in it to stop. The address works only on your computer (127.0.0.1) - nothing is exposed to your network.

Manual equivalent:

```
.venv\Scripts\python.exe manage.py preflight
.venv\Scripts\python.exe serve.py --open-browser
```

## Step 4 - Sign in

Open `instance\DEMO_CREDENTIALS.txt` with Notepad. It lists five accounts created with random strong passwords - `demo_admin` (Administrator), `demo_research`, `demo_risk`, `demo_compliance` and `demo_viewer` - so you can see how permissions change the interface. Sign in as `demo_admin` first. Keep this file private; delete or change these accounts before any shared deployment (`python manage.py reset-password demo_admin` generates a new password).

## Step 5 - Verify the installation

Double-click **`verify.bat`**. It runs the installation self-check (Python version, database, users, prices, transactions, scikit-learn and Copilot status) and the automated test suite (offline; typically under two minutes). It ends with **RESULT: all checks passed.** Optional real-provider checks:

```
.venv\Scripts\python.exe -m pytest --live tests\integration\test_live.py
```

## Using Visual Studio Code

Open the `FinE_AI` folder in VS Code, press Ctrl + Shift + P > **Python: Select Interpreter** > choose `.venv\Scripts\python.exe`. Use the integrated terminal (Ctrl + `) for the manual commands above. To debug, run `serve.py` with the Python debugger, or `python -m flask --app wsgi run --debug` for the development server (local use only).

## Configuring the Anthropic API key (AI Copilot)

1. Create an Anthropic account and an API key in the Claude Console (https://console.anthropic.com/). Usage is billed by Anthropic.
2. Open `.env` in the FinE AI folder with Notepad and set:

```
ANTHROPIC_API_KEY=your-key-here
ANTHROPIC_MODEL=claude-opus-5-5
```

3. Save, close the FinE AI window (Ctrl + C) and start `run.bat` again. The Copilot page now says "Connected to the Anthropic API" and shows the model and effort in use. The key stays on the server; it is never shown in the browser, logs or exports.

## Connecting optional data providers

| Provider | `.env` setting | What it unlocks | Where to get a key |
|---|---|---|---|
| Tiingo | `TIINGO_API_KEY` | Daily adjusted OHLCV for U.S. stocks and ETFs | https://www.tiingo.com/ (free tier) |
| EODHD | `EODHD_API_KEY` | Any EODHD symbol (the demo token covers only six) | https://eodhd.com/ |
| Alpha Vantage | `ALPHAVANTAGE_API_KEY` | Daily (unadjusted) prices | https://www.alphavantage.co/support/#api-key |
| FRED | `FRED_API_KEY` | Reliable S&P 500 / NASDAQ-100 index levels | https://fredaccount.stlouisfed.org/apikeys |
| SEC EDGAR | `SEC_USER_AGENT` | Declares who you are per SEC fair-access policy, e.g. `Jane Doe jane@example.com` | no key |

After editing `.env`, restart `run.bat`, then use **Data Sources > Refresh market prices** (or `python manage.py refresh-data`). To track an additional ticker, copy an existing row of `ASSETS` in `app/services/reference.py` and change its symbol, name, asset class, provider and provider symbol and run `python manage.py seed` followed by a refresh, or upload its prices as CSV.

## Importing datasets

- **ULB credit-card fraud data (genuine, 284,807 rows):** Data Sources > "Download ULB credit-card fraud data (151 MB)", or `python manage.py load-creditcard`. The file is MD5-verified and ingested in batches; then train a fraud model on dataset `ulb_creditcard` in Predictive Intelligence and run detection on it.
- **Your own transactions:** Data Sources > Upload transactions, using `app/static/templates/transactions_template.csv` (columns `external_id, timestamp, from_account, to_account, amount, currency, channel, merchant_category, counterparty_name, counterparty_country, origin_country, label, label_kind, description`).
- **IBM AMLworld / PaySim (synthetic research data):** download from Kaggle yourself, then upload with format `ibm_amlworld` or `paysim` (large files: split them or set `MAX_IMPORT_ROWS`).
- **Your own prices:** Data Sources > Upload price history (`date, open, high, low, close, adj_close, volume`).

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| "Python 3.14 was not found" | Python missing or not on PATH | Install from python.org with "Add python.exe to PATH"; reopen the window. |
| Package installation failed | No internet / proxy | Check the connection; behind a proxy run `set HTTPS_PROXY=http://proxy:port` first, then `setup.bat`. |
| "A required component could not be loaded" | Windows security (e.g. Smart App Control) blocked a compiled file | Run `.venv\Scripts\python.exe -c "import flask, sqlalchemy, reportlab, anthropic"` to see which. Do not disable security. If only the ML packages are blocked, uninstall them (`.venv\Scripts\python.exe -m pip uninstall -y numpy scipy scikit-learn`) - FinE AI switches to pure-Python models. |
| "OpenBLAS error: memory allocation failed" | Very little free RAM | Close other programs; FinE AI already caps BLAS threads at 2 (set `OPENBLAS_NUM_THREADS=1` in `.env` for less). |
| "Could not start the server on 127.0.0.1:5000" | Port in use | Set `SERVER_PORT=5050` in `.env` and restart; open http://127.0.0.1:5050. |
| A refresh fails for SPX / NDX | Keyless FRED access throttled | Add a free `FRED_API_KEY`, or ignore (they are reference series). |
| Copilot says "not configured" | No key | Add `ANTHROPIC_API_KEY` to `.env` and restart. |
| "Invalid username or password" / locked account | Wrong password or 5 failures | Wait 15 minutes or run `python manage.py reset-password demo_admin`. |
| "No market data loaded yet" or "Refresh market data first" | Setup ran offline or a provider failed | Data Sources > Refresh market prices, or `python manage.py refresh-data`. |
| Want a clean start | - | Stop the server, delete `instance\fine_ai.db`, run `setup.bat` again. |

Logs are in `instance\logs\fine_ai.log` (secrets are redacted). See also `docs/troubleshooting.md`.

## Daily operations cheat-sheet

| Task | Command (from the FinE_AI folder) |
|---|---|
| Start | `run.bat` |
| Refresh all data | `.venv\Scripts\python.exe manage.py refresh-data` |
| Back up the database | `.venv\Scripts\python.exe manage.py backup-db` |
| Restore a backup (server stopped) | `.venv\Scripts\python.exe manage.py restore-db instance\backups\<file>.db --yes` |
| Create a user | `.venv\Scripts\python.exe manage.py create-user alice --role risk_analyst` |
| Regenerate API docs | `.venv\Scripts\python.exe manage.py openapi` |
| All commands | `.venv\Scripts\python.exe manage.py --help` |

# 15. Demonstration Mode

## Demonstrating without external API keys

After `setup.bat` (online) every page is populated without any personal key: real market data via the EODHD demo token, Cboe, EIA, U.S. Treasury, Federal Reserve, BLS, World Bank, SEC and OFAC; the bundled UCI credit data; and clearly labelled synthetic transactions for fraud/AML. The demo pipeline has already created a model portfolio and a paper portfolio, seven backtests, eight trained models, fraud and AML runs, two screenings, an investigation case and an executive report. Only the AI Copilot needs your Anthropic key; without it, show the configuration screen and explain the design (Chapter 11).

What is real and what is synthetic - say it explicitly in an interview:

| Real (genuine public data) | Synthetic (labelled) |
|---|---|
| Prices of AAPL, AMZN, TSLA, VTI, BTC-USD, EURUSD, VIX, WTI, Brent; Treasury yields; FX; CPI; unemployment; payrolls; GDP growth; SEC fundamentals; OFAC SDN list; UCI German Credit; ULB fraud data (after download) | Customers, accounts and transactions used for AML/fraud demos (`SYN-` references, orange SYNTHETIC badges); `SYN-*` price series only in offline mode |

## Recommended 10-15 minute presentation

| Minute | Page | What to show and say |
|---|---|---|
| 0-1 | Login | "One platform for research, risk and financial crime; local, auditable, honest about data." Mention five roles. |
| 1-2.5 | Executive Overview | KPI tiles, market tiles with source and as-of date, portfolio vs benchmark, data freshness table. "Nothing here is hard-coded - every number comes from a service." |
| 2.5-3.5 | Market Intelligence | Click AAPL; switch range to 10Y; show SMA overlays, volume, the 10-year Treasury series, Apple's SEC fundamentals and the correlation heat map. |
| 3.5-4.5 | Quant Research | Compute indicators for TSLA; show RSI and MACD; point out "ATR available because EODHD supplies genuine high/low"; show the signal scanner. |
| 4.5-6 | Strategy Backtesting | Run the 50/200 crossover on VTI with 5/5 bps costs; explain next-bar execution and the assumptions panel; compare with volatility-target and multi-factor runs; export PDF. |
| 6-7 | Portfolio Management + Optimization | Holdings and P&L, time-weighted performance vs VTI; run max-Sharpe with a 40% cap and show the efficient frontier and its assumptions. |
| 7-8.5 | Risk Analytics | VaR/ES by four methods, Monte Carlo histogram, risk contributions; Stress tab (-20% equity, rates +200 bp, worst 20-day window); Credit tab (ECL by grade, calibration). |
| 8.5-9.5 | Predictive Intelligence | Open the HAR volatility model card: chronological split with purge gap, baselines beaten; then the return model: "it does not beat the mean - and the platform says so." |
| 9.5-10.5 | Fraud Detection | Open a critical alert: indicators, evidence, anomaly percentile, model probability, account history; set status "in review" with a note; "alerts are leads, not proof." |
| 10.5-12 | AML Monitoring | Alerts by rule; open the highest-scoring alert and its transactions; customer profile with score components; Sanctions tab: screen "Bank Melli Iran" (potential match) and a random name ("no potential match is not a clearance"). |
| 12-13 | Investigation Cases | Open the demo case; add a note; attach a transaction; record a decision with rationale; show the append-only audit trail. |
| 13-14 | AI Copilot | With a key: ask "Which assets contribute most to my portfolio's volatility?" and show the tool calls and citations. Without: show the configuration message and explain tools, citations and prompt-injection defences. |
| 14-15 | Reports + Data Sources | Generate an executive PDF; show the source registry with licences, limitations and health checks; close with limitations and next steps. |

Tip: rehearse with `demo_viewer` to show that restricted pages and buttons are hidden or disabled and that the API returns HTTP 403.

## Screen tour

The screenshots below were captured automatically by the browser smoke test (`scripts/verification/ui_smoke.py`, headless Microsoft Edge) from the reference build, signed in as `demo_admin`. Your values will differ because prices and lists are refreshed when you run setup.

[[image:images/screenshots/executive.png|Executive Overview - KPIs, market tiles with source and as-of date, portfolio vs. benchmark, data freshness|165]]

[[image:images/screenshots/market.png|Market Intelligence - price history, overlays, macro series, SEC fundamentals, correlations|165]]

[[image:images/screenshots/quant.png|Quant Research - technical indicators and the signal scanner|165]]

[[image:images/screenshots/backtesting.png|Strategy Backtesting - configuration, assumptions and stored runs|165]]

[[image:images/screenshots/portfolio.png|Portfolio Management - holdings, P&L and time-weighted performance|165]]

[[image:images/screenshots/optimization.png|Portfolio Optimization - methods, constraints and efficient frontier|165]]

[[image:images/screenshots/risk.png|Risk Analytics - VaR and Expected Shortfall by method, contributions, stress and credit tabs|165]]

[[image:images/screenshots/predictive.png|Predictive Intelligence - model registry and model cards with baselines|165]]

[[image:images/screenshots/fraud.png|Fraud Detection - prioritised alerts with explainable indicators|165]]

[[image:images/screenshots/aml.png|AML Monitoring - alerts by typology, customer risk, sanctions screening and rules|165]]

[[image:images/screenshots/cases.png|Investigation Cases - case list, evidence, notes, decisions and audit trail|165]]

[[image:images/screenshots/copilot.png|AI Copilot - shown here without an API key: the page explains how to configure it and never simulates answers|165]]

[[image:images/screenshots/data_sources.png|Data Sources - registry with provenance, licence, health and refresh actions|165]]

[[image:images/screenshots/reports.png|Reports and Exports - PDF, CSV and JSON reports|165]]

[[image:images/screenshots/settings.png|Settings and Administration - users, roles, system information and audit log|165]]

# 16. Deployment Guide

## Local demonstration vs. deployable environment

[[diagram:deployment]]

| Aspect | Local demo (tested) | Multi-user deployment (guidance) |
|---|---|---|
| Configuration | `FINE_ENV=development`, `.env` | `FINE_ENV=production`; secrets from a vault or the service environment |
| Server | Waitress on 127.0.0.1:5000 via `run.bat` | Waitress (Windows) or Gunicorn (Linux) behind a reverse proxy |
| Database | SQLite file | PostgreSQL (`DATABASE_URL=postgresql+psycopg://...`) |
| Transport | HTTP on loopback | HTTPS only (TLS at the proxy), `SESSION_COOKIE_SECURE=true`, `BEHIND_PROXY=true`, `FORCE_HTTPS=true` |
| Accounts | Demo accounts with random passwords | Named accounts; demo users disabled in production |
| Background tasks | In-process thread, one heavy job | Same, or move heavy jobs to a queue worker (future) |

What was **actually tested** in this build: local Windows operation with Waitress and SQLite; the PostgreSQL driver and SQLAlchemy dialect load (no PostgreSQL server was available). Everything else in this chapter is guidance for a future deployment and was not executed.

## Environment variables

All settings are listed and explained in `.env.example`. Production essentials: `FINE_ENV=production`, a long random `SECRET_KEY` (for example the 64 hexadecimal characters printed by `python -c "import secrets; print(secrets.token_hex(32))"`; the app refuses to start in production without one), `DATABASE_URL`, `SESSION_COOKIE_SECURE=true`, `BEHIND_PROXY=true` when behind a proxy, `FORCE_HTTPS=true`, provider keys as needed, `LOG_LEVEL=INFO`.

## WSGI servers

```
# Windows
.venv\Scripts\waitress-serve --listen=127.0.0.1:8000 --threads=8 wsgi:app
# Linux
.venv/bin/gunicorn -w 3 -b 127.0.0.1:8000 --timeout 300 wsgi:app
```

Run the server as a non-administrator service account (Windows: a scheduled task or a service wrapper such as NSSM; Linux: a systemd unit with `Restart=on-failure`).

## PostgreSQL

```
CREATE DATABASE fine_ai;
CREATE USER fine WITH PASSWORD '<strong password>';
GRANT ALL PRIVILEGES ON DATABASE fine_ai TO fine;
-- then: DATABASE_URL=postgresql+psycopg://fine:<password>@db-host:5432/fine_ai
python manage.py init-db && python manage.py seed && python manage.py create-user admin --role admin
```

## HTTPS and reverse proxy

Terminate TLS at nginx, Caddy or IIS Application Request Routing; forward to the WSGI server on localhost; set `X-Forwarded-Proto` and `X-Forwarded-For`; enable HSTS (FinE AI adds it on HTTPS requests). Example nginx location: `proxy_pass http://127.0.0.1:8000; proxy_set_header X-Forwarded-Proto $scheme; proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for; client_max_body_size 50m;`.

## Secret storage

Never commit `.env`. In production prefer Windows Credential Manager / DPAPI-protected service configuration, Azure Key Vault, AWS Secrets Manager or HashiCorp Vault, injected as environment variables. Rotate the Anthropic and provider keys periodically; rotating `SECRET_KEY` signs everyone out.

## Logging and monitoring

Application logs rotate in `instance/logs/fine_ai.log` (2 MB × 3) with secrets redacted; the audit trail is in the database. Monitor `GET /api/v1/health` (no authentication, reveals no configuration), failed logins and permission denials in the audit log, ingestion job failures, provider health checks and disk space. Forward logs to a SIEM in an enterprise setting.

## Database backups and recovery

- SQLite: `python manage.py backup-db` uses SQLite's online backup API (consistent while the server runs) and writes `instance/backups/fine_ai_<timestamp>.db`. Restore with the server stopped: `python manage.py restore-db <file> --yes` (integrity check first; the previous database is kept as `.before_restore`).
- PostgreSQL: `pg_dump -Fc fine_ai > fine_ai.dump`; restore with `pg_restore -d fine_ai fine_ai.dump`. Schedule daily backups, keep off-site copies and test restores.
- Also back up `.env` (securely), `instance/models/` and `reports/` if they matter to you. Raw downloads can be re-fetched.

## Operational security checklist

| Area | Check before go-live |
|---|---|
| Transport | HTTPS everywhere; secure cookies; HSTS. |
| Accounts | `FINE_ENV=production`; demo accounts removed; strong unique administrator password. |
| Access | Least-privilege roles for every user; periodic access review using the audit log. |
| Hosting | Server runs as a non-administrator account; database not exposed publicly. |
| Secrets | Stored in a vault; key rotation schedule agreed. |
| Recovery | Backups scheduled and a restore tested. |
| Dependencies | Versions pinned; security updates applied only after `verify.bat` passes again. |
| Compliance | High-risk-jurisdiction list, screening threshold and rule thresholds reviewed and signed off by compliance. |
| Licences | Data-provider terms reviewed for your use case (especially any redistribution). |
