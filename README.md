# FinE AI

**AI-powered financial intelligence, quantitative research, risk analytics and financial-crime platform.**

FinE AI brings quantitative research, strategy backtesting, portfolio management and optimisation, market and credit risk analytics, predictive machine learning, transaction fraud detection, anti-money-laundering (AML) monitoring, sanctions screening, investigation case management and an Anthropic-powered AI Copilot into one local web application with one data model.

It is a research and decision-support tool. It is not a licensed financial institution, a certified banking product or investment, legal or compliance advice, and it executes no real trades.

---

## Start here (Windows, no administrator rights)

1. Install **Python 3.14** from https://www.python.org/downloads/windows/ (tick "Add python.exe to PATH").
2. Extract this folder, for example to `C:\Projects\FinE_AI`.
3. Double-click **`setup.bat`** (3-10 minutes; downloads packages and public data).
4. Double-click **`run.bat`** - your browser opens at http://127.0.0.1:5000.
5. Sign in with an account from **`instance\DEMO_CREDENTIALS.txt`** (start with `demo_admin`).

Step-by-step help with screenshots, PowerShell and manual alternatives: [QUICKSTART.md](QUICKSTART.md) and Chapter 14 of `docs/FinE_AI_Documentation.pdf`.

## What is inside

| Area | Capabilities |
|---|---|
| Executive overview | KPIs, market tiles with source and as-of date, portfolio vs. benchmark, data freshness |
| Market intelligence | Prices for equities, ETF, crypto, FX, VIX and oil; Treasury yields, FX, CPI, employment, GDP; SEC XBRL fundamentals; correlations |
| Quant research | 11 causal indicators (SMA, EMA, RSI, MACD, Bollinger, ATR, OBV, ...), signal scanner, factors, volatility screens |
| Backtesting | 8 strategies, next-bar execution, commission and slippage, stop-loss/take-profit with gap fills, benchmark comparison |
| Portfolios | Model and paper portfolios, average-cost P&L, time-weighted returns, allocation and concentration |
| Optimisation | Equal weight, inverse volatility, minimum variance, maximum Sharpe, risk parity; weight bounds; efficient frontier |
| Risk | VaR and Expected Shortfall (historical, parametric, Monte Carlo, bootstrap), contributions, beta, 11 stress scenarios, credit PD/LGD/EAD/ECL |
| Predictive ML | Return, volatility (HAR), trend, regimes, asset clusters, credit PD, fraud, anomalies - with baselines, purge gaps, walk-forward, drift |
| Fraud detection | 10 explainable rules + anomaly percentile + supervised model; prioritised alerts; analyst workflow |
| AML monitoring | 9 typologies (structuring, rapid movement, fan-in/out, jurisdictions, round amounts, dormancy, profile deviation, round-tripping); customer risk scores |
| Sanctions screening | OFAC SDN list with aliases, Jaro-Winkler matching, explicit outcome states |
| Cases | Investigation cases with evidence links, notes, decisions and an append-only audit trail |
| AI Copilot | Claude via the Anthropic API with 21 read-only, permission-checked data tools and source citations |
| Platform | Data-source registry, CSV imports, PDF/CSV/JSON reports, users and roles, audit log, REST API with OpenAPI |

## Data

Genuine public data wherever it exists: EODHD (documented demo token), Cboe, U.S. EIA, U.S. Treasury, Federal Reserve H.10, BLS, World Bank, SEC EDGAR, OFAC, UCI German Credit (bundled, CC BY 4.0) and the ULB credit-card fraud data (download on request). Customer-level AML transactions are **synthetic and labelled as such** because real ones are confidential. Data is end-of-day, never presented as real-time. See [DATA_SOURCES.md](DATA_SOURCES.md).

## Technology

Python 3.14 - Flask 3.1 - SQLAlchemy 2.1 + Alembic - SQLite (PostgreSQL supported) - Waitress - ReportLab - Anthropic Python SDK - optional NumPy / SciPy / scikit-learn - Bootstrap 5 + Chart.js 4 (bundled locally) - pytest + coverage. Exact versions are pinned in `requirements-*.txt`.

## Project layout

```
app/                    application package
  engines/              pure analytics: quantitative, backtesting, portfolio, risk, prediction, fraud, aml, screening
  integrations/         data-provider adapters and dataset loaders
  services/             business logic, permissions, persistence
  routes/               web pages and REST API (/api/v1)
  models/               SQLAlchemy models (39 tables)
  security/ reporting/ utilities/ templates/ static/
migrations/             Alembic schema migrations
tests/                  unit, integration, application, security and opt-in live tests
scripts/                setup helper and verification scripts (HTTP and browser smoke tests)
data/demo/              bundled UCI German Credit data with attribution
docs/                   manuals (PDF), Markdown guides, API spec, screenshots
setup.bat / run.bat / verify.bat (and .ps1 equivalents)
manage.py               command-line tools (python manage.py --help)
```

## Everyday commands

| Task | Command |
|---|---|
| Start | `run.bat` |
| Verify the installation | `verify.bat` |
| Refresh all data | `.venv\Scripts\python.exe manage.py refresh-data` |
| Load the ULB fraud dataset | `.venv\Scripts\python.exe manage.py load-creditcard` |
| Back up the database | `.venv\Scripts\python.exe manage.py backup-db` |
| Create a user | `.venv\Scripts\python.exe manage.py create-user alice --role risk_analyst` |
| All commands | `.venv\Scripts\python.exe manage.py --help` |

## AI Copilot

Add your key to `.env` (`ANTHROPIC_API_KEY=...`) and restart `run.bat`. The default model is `claude-opus-5-5`; server-side refusal fallback is enabled for models that support it and can be switched off with `ANTHROPIC_FALLBACKS=off`. The key stays on the server. Without a key the Copilot page explains how to configure it; it never simulates answers.

## Documentation

| Document | Contents |
|---|---|
| `docs/FinE_AI_Documentation.pdf` | Complete 20-chapter manual: problem, approach, architecture, stack, data, methods, security, installation, demo, deployment, testing, glossary, references |
| `docs/FinE_AI_Interview_Pack.pdf` | Pitch, explanations, demo script, likely questions, trade-offs |
| [QUICKSTART.md](QUICKSTART.md) | Installation and first run |
| [docs/user_guide.md](docs/user_guide.md) | What each page does |
| [docs/architecture.md](docs/architecture.md) | Developer and architecture guide |
| [API_DOCUMENTATION.md](API_DOCUMENTATION.md) | REST API reference (also `docs/api/openapi.json`) |
| [docs/deployment.md](docs/deployment.md) | Deployment guide |
| [docs/troubleshooting.md](docs/troubleshooting.md) | Problems and fixes |
| [SECURITY.md](SECURITY.md) | Security model and reporting |
| [DATA_SOURCES.md](DATA_SOURCES.md) | Sources, licences and limitations |
| [CHANGELOG.md](CHANGELOG.md) | Release notes |

## Limitations

End-of-day data only; the EODHD demo token covers six instruments and index levels need a free FRED key. Fraud and AML quality is measured on synthetic typologies. Designed for one analyst or a small team on one machine (SQLite, one heavy background job at a time). The PostgreSQL, Gunicorn and HTTPS deployment path is documented but was not exercised in this build. No penetration, load or formal accessibility testing has been performed.

## Licence

Source code: MIT (see [LICENSE](LICENSE)). Third-party data keeps its own licence (see [DATA_SOURCES.md](DATA_SOURCES.md)); bundled UCI German Credit data is CC BY 4.0. Bundled Bootstrap and Chart.js are MIT-licensed.
