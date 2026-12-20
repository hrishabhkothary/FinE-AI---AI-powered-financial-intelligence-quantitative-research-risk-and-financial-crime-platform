# FinE AI REST API

Generated from the application's route table by `docs/build/build_api_docs.py` (FinE AI 1.0.0). The machine-readable
OpenAPI 3.0 specification is in `docs/api/openapi.json` and, for a signed-in user, at `GET /api/v1/openapi.json`.

## Conventions

- **Base path:** `/api/v1`. JSON in, JSON out.
- **Authentication:** the same session cookie (`fine_session`) as the web pages. Sign in through `POST /login`.
- **Permissions:** each operation lists the permission it requires; roles map to permissions (see SECURITY.md).
  Missing permission returns HTTP 403.
- **CSRF:** every `POST`, `PUT`, `PATCH` and `DELETE` needs the header `X-CSRFToken`. The token is in the
  `<meta name="csrf-token">` tag of any signed-in page (and in the login form's `csrf_token` field).
- **Envelope:** success `{"data": ..., "meta": {...}}`; error `{"error": {"code": "...", "message": "..."}}`.
  Dates are ISO 8601; undefined numbers are `null`, never `NaN`.
- **Pagination:** list endpoints that page accept `page` (from 1) and `per_page` (up to 200) and return totals in `meta`.
- **Background work:** downloads, model training and detection runs return HTTP 202 with a task; poll
  `GET /api/v1/tasks/{task_id}` until its status is `success` or `failed`.
- **Rate limits:** compute-heavy operations (backtests, optimisation, risk, stress, training, detection runs, screening,
  Copilot, data refresh) have per-user limits per minute; exceeding them returns HTTP 429 with `Retry-After`.
- **Status codes:** 200/201 success, 202 accepted (task), 400 bad JSON or CSRF failure, 401 not signed in, 403 forbidden,
  404 not found, 409 conflict (for example no data loaded yet), 413 upload too large, 422 validation error,
  429 rate limited, 5xx server or upstream provider error.

## Example: calling the API from Python

```python
import re
import requests

BASE = "http://127.0.0.1:5000"
s = requests.Session()
login_page = s.get(f"{BASE}/login").text
token = re.search(r'name="csrf_token" type="hidden" value="([^"]+)"', login_page).group(1)
s.post(f"{BASE}/login", data={"username": "demo_risk", "password": "<from DEMO_CREDENTIALS.txt>", "csrf_token": token})

portfolios = s.get(f"{BASE}/api/v1/portfolios").json()["data"]
csrf = re.search(r'name="csrf-token" content="([^"]+)"', s.get(f"{BASE}/").text).group(1)
risk = s.post(f"{BASE}/api/v1/risk/{portfolios[0]['id']}/compute", json={"confidence": 0.99},
              headers={"X-CSRFToken": csrf}).json()
print(risk["data"])
```

## Operations (105 in total)


### System

| Method | Path | Purpose | Permission |
|---|---|---|---|
| `GET` | `/api/v1/health` | Liveness probe (no authentication; reveals no configuration). | none |
| `GET` | `/api/v1/me` | Current user, role and permissions. | market:read |
| `GET` | `/api/v1/openapi.json` | OpenAPI 3.0 description generated from the live route table. | market:read |
| `GET` | `/api/v1/tasks/{task_id}` | Status/result of a background task (downloads, training, detection runs). | market:read |

### Executive overview

| Method | Path | Purpose | Permission |
|---|---|---|---|
| `GET` | `/api/v1/dashboard` | Executive overview payload (markets, portfolio, risk, models, financial crime, data freshness). | market:read |

### Markets

| Method | Path | Purpose | Permission |
|---|---|---|---|
| `GET` | `/api/v1/companies` | Companies with SEC EDGAR fundamentals stored. | market:read |
| `GET` | `/api/v1/companies/{ticker}/fundamentals` | SEC XBRL fundamentals and derived ratios for a ticker. | market:read |
| `GET` | `/api/v1/macro/highlights` | Key macro indicators (yields, spread, CPI YoY, unemployment, FX, GDP growth). | market:read |
| `GET` | `/api/v1/macro/series` | Macro-economic series with latest value, date and source. | market:read |
| `GET` | `/api/v1/macro/series/{code}` | History of one macro series. | market:read |
| `GET` | `/api/v1/market/assets` | All instruments with latest price, changes, volatility, source and as-of date. | market:read |
| `GET` | `/api/v1/market/assets/{symbol}/history` | Daily OHLCV history (split/dividend-adjusted by default). | market:read |
| `GET` | `/api/v1/market/correlation` | Correlation matrix of daily returns: ?symbols=AAPL,VTI&lookback=252. | market:read |
| `GET` | `/api/v1/market/factors` | Cross-sectional factor snapshot (momentum, volatility, trend). | market:read |
| `GET` | `/api/v1/market/indicator-catalog` | Supported technical indicators and default parameters. | market:read |
| `POST` | `/api/v1/market/indicators` | Compute indicators for a symbol: {symbol, indicators:[{name, ...params}], start, end}. | market:read |
| `GET` | `/api/v1/market/signals` | Technical signal scan across instruments (RSI, crosses, bands, volatility spikes). | market:read |
| `GET` | `/api/v1/market/volatility` | Instruments with unusually high 20-day volatility versus their past year. | market:read |

### Quant research

| Method | Path | Purpose | Permission |
|---|---|---|---|
| `GET` | `/api/v1/signals/latest` | Current signal of reference strategies per instrument (no orders are placed). | market:read |

### Backtesting

| Method | Path | Purpose | Permission |
|---|---|---|---|
| `POST` | `/api/v1/backtests` | Run and store a backtest: {strategy, symbols, parameters, start_date, end_date, initial_capital, | research:run |
| `GET` | `/api/v1/backtests` | Stored backtest runs (paginated). | market:read |
| `POST` | `/api/v1/backtests/compare` | Compare 2-6 runs: {ids: [..]}. | market:read |
| `GET` | `/api/v1/backtests/{run_id}` | Full backtest result: metrics, equity curve, trades, assumptions. | market:read |
| `DELETE` | `/api/v1/backtests/{run_id}` | Delete a stored backtest. | research:run |
| `GET` | `/api/v1/strategies` | Strategy catalogue with parameter specifications. | market:read |

### Portfolios

| Method | Path | Purpose | Permission |
|---|---|---|---|
| `POST` | `/api/v1/optimize` | Allocate across assets: {symbols, method, min_weight, max_weight, lookback, shrinkage, risk_free}. | research:run |
| `POST` | `/api/v1/optimize/create-portfolio` | Create a model portfolio from weights: {name, weights:{SYM: w}, capital}. | portfolio:write |
| `GET` | `/api/v1/portfolios` | Portfolios visible to the user. | portfolio:read |
| `POST` | `/api/v1/portfolios` | Create a portfolio: {name, description, portfolio_type (model/paper), benchmark, initial_cash}. | portfolio:write |
| `GET` | `/api/v1/portfolios/{pid}` | Holdings, P&L, allocation and concentration. | portfolio:read |
| `DELETE` | `/api/v1/portfolios/{pid}` | Archive (soft-delete) a portfolio. | portfolio:write |
| `GET` | `/api/v1/portfolios/{pid}/correlation` | Correlation matrix of current holdings. | portfolio:read |
| `GET` | `/api/v1/portfolios/{pid}/performance` | Valuation history, time-weighted index, drawdown and benchmark comparison. | portfolio:read |
| `GET` | `/api/v1/portfolios/{pid}/trades` | Trade blotter. | portfolio:read |
| `POST` | `/api/v1/portfolios/{pid}/trades` | Record a trade or paper trade: {symbol, side, quantity, trade_date, price, fees, notes, paper}. | portfolio:write |
| `DELETE` | `/api/v1/portfolios/{pid}/trades/{tid}` | Delete a (non-paper) trade; holdings are re-derived and validated. | portfolio:write |

### Risk

| Method | Path | Purpose | Permission |
|---|---|---|---|
| `GET` | `/api/v1/credit/exposures` | Scored credit exposures (paginated, optional ?grade=). | risk:read |
| `GET` | `/api/v1/credit/summary` | Credit portfolio: PD model, EAD, ECL by grade, largest expected losses. | risk:read |
| `GET` | `/api/v1/risk/reports` | Stored risk reports (optionally ?portfolio_id=). | risk:read |
| `GET` | `/api/v1/risk/reports/{rid}` | One stored risk report. | risk:read |
| `GET` | `/api/v1/risk/scenarios` | Pre-defined stress scenarios and supported custom scenario types. | risk:read |
| `POST` | `/api/v1/risk/{pid}/compute` | VaR / ES (historical, parametric, Monte Carlo, bootstrap), contributions, betas, correlation. | risk:read |
| `POST` | `/api/v1/risk/{pid}/reports` | Generate and store a full risk report (metrics, stress, recommendations). | risk:run |
| `POST` | `/api/v1/risk/{pid}/stress` | Run stress scenarios: {scenarios: [keys], custom: [{type, ...}]}. | risk:run |

### Predictive intelligence

| Method | Path | Purpose | Permission |
|---|---|---|---|
| `GET` | `/api/v1/ml/catalog` | Tasks, algorithms (with availability), symbols, datasets and scikit-learn status. | ml:read |
| `GET` | `/api/v1/ml/models` | Model registry (?task=&status=). | ml:read |
| `GET` | `/api/v1/ml/models/{mid}` | Model card: metrics, baselines, walk-forward results, importance, limitations, predictions. | ml:read |
| `PATCH` | `/api/v1/ml/models/{mid}` | Activate or archive a model version: {status}. | ml:train |
| `GET` | `/api/v1/ml/models/{mid}/drift` | Feature drift (PSI) between the training window and recent data. | ml:read |
| `POST` | `/api/v1/ml/models/{mid}/predict` | Run a stored price model on the newest data and store the prediction. | ml:train |
| `POST` | `/api/v1/ml/monitoring/refresh` | Fill realised outcomes for matured predictions and summarise live accuracy. | ml:read |
| `GET` | `/api/v1/ml/predictions` | Prediction history (?subject=). | ml:read |
| `POST` | `/api/v1/ml/train` | Train a model: {task, algorithm, symbol / dataset, horizon, lgd, ccf}. Runs as a background task. | ml:train |

### Fraud detection

| Method | Path | Purpose | Permission |
|---|---|---|---|
| `GET` | `/api/v1/fraud/alerts` | Fraud alerts (?status=&priority=&dataset=&min_score=). | fraud:read |
| `GET` | `/api/v1/fraud/alerts/{aid}` | Alert detail with explanation and account history. | fraud:read |
| `PATCH` | `/api/v1/fraud/alerts/{aid}` | Update alert: {status, note, assigned_to}. | fraud:write |
| `GET` | `/api/v1/fraud/config` | Fraud rule thresholds, weights and alert threshold. | fraud:read |
| `PUT` | `/api/v1/fraud/config` | Update fraud settings (partial object). | fraud:write |
| `POST` | `/api/v1/fraud/run` | Run fraud detection: {dataset, use_model, days}. Background task. | fraud:write |
| `GET` | `/api/v1/fraud/stats` | Alert counts, last run statistics and available datasets. | fraud:read |

### AML monitoring

| Method | Path | Purpose | Permission |
|---|---|---|---|
| `GET` | `/api/v1/aml/alerts` | AML alerts (?status=&priority=&rule=&customer_id=). | aml:read |
| `GET` | `/api/v1/aml/alerts/{aid}` | AML alert with evidence and transactions. | aml:read |
| `PATCH` | `/api/v1/aml/alerts/{aid}` | Update AML alert: {status, note, assigned_to}. | aml:write |
| `GET` | `/api/v1/aml/config` | AML rule configuration (thresholds, windows, high-risk jurisdictions). | aml:read |
| `PUT` | `/api/v1/aml/config` | Update AML rule parameters: {rule_key: {param: value}}. | aml:write |
| `GET` | `/api/v1/aml/customers` | Customer / entity risk list (?category=&q=). | aml:read |
| `GET` | `/api/v1/aml/customers/{cid}` | Customer risk profile: components, accounts, activity, counterparties, alerts, cases, screening. | aml:read |
| `POST` | `/api/v1/aml/rescore` | Recompute every customer's risk score. | aml:write |
| `POST` | `/api/v1/aml/run` | Run AML transaction monitoring on a dataset: {dataset}. Background task. | aml:write |
| `GET` | `/api/v1/aml/stats` | AML statistics by status, rule, priority and customer risk. | aml:read |

### Sanctions screening

| Method | Path | Purpose | Permission |
|---|---|---|---|
| `POST` | `/api/v1/screening/batch` | Screen all customers against the loaded list. Background task. | aml:write |
| `GET` | `/api/v1/screening/results` | Screening results (?status=&disposition=). | aml:read |
| `PATCH` | `/api/v1/screening/results/{rid}` | Disposition a potential match: {disposition, note}. | aml:write |
| `POST` | `/api/v1/screening/screen` | Screen a name: {name, entity_type, customer_id, threshold}. | aml:write |
| `GET` | `/api/v1/screening/status` | Loaded watchlists, version, age and coverage gaps. | aml:read |
| `GET` | `/api/v1/screening/watchlist` | Search the loaded OFAC SDN list (?q=). | aml:read |

### Investigation cases

| Method | Path | Purpose | Permission |
|---|---|---|---|
| `GET` | `/api/v1/cases` | Investigation cases (?status=&priority=&case_type=&assigned_to=). | cases:read |
| `POST` | `/api/v1/cases` | Create a case: {title, case_type, priority, customer_id, summary, assigned_to, due_date, links}. | cases:write |
| `POST` | `/api/v1/cases/from-alert` | Open a case from an alert: {alert_type: aml_alert/fraud_alert/screening_result, alert_id}. | cases:write |
| `GET` | `/api/v1/cases/stats` | Case statistics and allowed statuses/decisions. | cases:read |
| `GET` | `/api/v1/cases/{cid}` | Case with notes, linked records and full event history. | cases:read |
| `PATCH` | `/api/v1/cases/{cid}` | Update status, priority, assignee, due date or summary. | cases:write |
| `POST` | `/api/v1/cases/{cid}/decision` | Record the decision and close: {decision, rationale}. | cases:write |
| `POST` | `/api/v1/cases/{cid}/links` | Attach a supporting record: {object_type, object_id, note}. | cases:write |
| `POST` | `/api/v1/cases/{cid}/notes` | Add an investigation note: {body}. | cases:write |

### AI Copilot

| Method | Path | Purpose | Permission |
|---|---|---|---|
| `POST` | `/api/v1/copilot/chat` | Ask the Copilot: {message, conversation_id}. Uses server-side Anthropic API calls and allowlisted tools. | copilot:use |
| `GET` | `/api/v1/copilot/conversations` | The user's conversations. | copilot:use |
| `GET` | `/api/v1/copilot/conversations/{cid}` | Conversation with messages, tool calls, citations and usage. | copilot:use |
| `DELETE` | `/api/v1/copilot/conversations/{cid}` | Delete a conversation. | copilot:use |
| `GET` | `/api/v1/copilot/status` | Whether the Copilot is configured (never returns the key). | copilot:use |

### Data sources

| Method | Path | Purpose | Permission |
|---|---|---|---|
| `GET` | `/api/v1/data/jobs` | Ingestion job history (?source=). | data:read |
| `POST` | `/api/v1/data/refresh/{kind}` | Refresh / load data: market / macro / fundamentals / sanctions / german_credit / creditcard / synthetic_transactions. | data:ingest |
| `GET` | `/api/v1/data/sources` | Data-source registry: provider, licence, nature, coverage, limitations, freshness, health. | data:read |
| `POST` | `/api/v1/data/sources/{key}/health` | Run a live health check against one provider. | data:read |
| `POST` | `/api/v1/data/upload/prices` | Upload an OHLCV CSV for a new user symbol (fields: file, symbol, name, asset_class). | data:ingest |
| `POST` | `/api/v1/data/upload/transactions` | Upload a transactions CSV (multipart field 'file'; optional 'format': fine_standard/ibm_amlworld/paysim). | data:ingest |

### Reports

| Method | Path | Purpose | Permission |
|---|---|---|---|
| `POST` | `/api/v1/reports` | Generate a report: {type, format, params}. | reports:generate |
| `GET` | `/api/v1/reports` | Generated report artifacts. | market:read |
| `GET` | `/api/v1/reports/types` | Report types, required permission and formats. | market:read |
| `GET` | `/api/v1/reports/{aid}/download` | Download a generated report file. | market:read |

### Administration

| Method | Path | Purpose | Permission |
|---|---|---|---|
| `GET` | `/api/v1/admin/audit` | Audit trail (?action=&username=&outcome=). | admin:manage |
| `GET` | `/api/v1/admin/system` | Versions, configuration flags (no secrets), ML availability and the role matrix. | market:read |
| `GET` | `/api/v1/admin/users` | All users. | admin:manage |
| `POST` | `/api/v1/admin/users` | Create a user: {username, role, full_name, email, password?} (password generated if omitted). | admin:manage |
| `PATCH` | `/api/v1/admin/users/{uid}` | Change role, activate/deactivate or reset password: {role, active, reset_password}. | admin:manage |
