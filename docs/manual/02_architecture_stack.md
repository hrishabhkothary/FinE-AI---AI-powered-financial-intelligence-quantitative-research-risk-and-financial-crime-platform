# 4. Complete System Architecture

## High-level architecture

FinE AI is a modular monolith: one deployable Flask application whose code is separated into clear layers. A modular monolith is the right choice for this scale - it keeps transactions, deployment and debugging simple on a single Windows machine - while the layer boundaries (routes, services, engines, integrations, models) would allow individual services to be extracted later.

[[diagram:architecture]]

Information flows top-down: the browser calls JSON endpoints; endpoints check authentication, permissions, CSRF and rate limits, validate input and call a service; services orchestrate engines (pure computation), integrations (external data) and the ORM (persistence); results return as JSON envelopes (`{"data": ..., "meta": ...}`) or generated files.

## Backend architecture

| Layer | Location | Responsibility |
|---|---|---|
| Application factory | `app/__init__.py`, `app/config.py`, `app/extensions.py` | Builds the Flask app from environment-based configuration; registers extensions, blueprints, error handlers, security headers, logging with secret redaction and the CLI; caps native thread pools for 8 GB machines. |
| Routes | `app/routes/` (`auth.py`, `pages.py`, `api/*.py`) | Server-rendered page shells, login/logout, and 105 JSON API operations grouped by domain. Thin: validation and delegation only. |
| Security | `app/security/rbac.py`, `guards.py` | Roles and permissions, `api_permission` / `page_permission` decorators, rate limiter, security headers, log redaction. |
| Services | `app/services/` | Business logic and orchestration; the single source of truth used by pages, API, reports, dashboard and Copilot. |
| Engines | `app/engines/` | Pure computation without database access: quantitative maths, indicators, backtesting, portfolio, risk, prediction, fraud, AML and screening. Unit-testable in isolation. |
| Integrations | `app/integrations/` | Adapters for external providers and datasets behind one resilient HTTP client. |
| Models | `app/models/` | SQLAlchemy ORM models (39 tables) with constraints and indexes; Alembic migrations in `migrations/`. |
| Reporting | `app/reporting/pdf.py`, `app/services/report_service.py` | PDF/CSV/JSON report generation. |
| CLI | `app/cli.py`, `manage.py` | Setup, data refresh, demo pipeline, users, verification, backup/restore, OpenAPI export. |
| Server | `serve.py`, `wsgi.py` | Waitress server for Windows; WSGI entry point for Gunicorn on Linux. |

Long operations (dataset downloads, model training, detection runs, provider refreshes) run through `app/services/tasks.py`, a small background runner that allows **one heavy task at a time** (protecting memory) and exposes progress at `GET /api/v1/tasks/<id>`.

## Frontend architecture

The interface is server-rendered HTML (Jinja2) plus self-hosted static assets - no Node.js, no build step and no internet needed to render it. Bootstrap 5.3.9 provides layout primitives, tabs and responsive behaviour; Chart.js 4.6.3 draws charts; `app/static/js/fine.js` is the shared front-end library (CSRF-aware API client, background-task polling, safe DOM builders that insert untrusted text with `textContent`, formatters, sortable/paginated tables, provenance badges, chart helpers with a crosshair and a "Table" view of every chart, and a sanitising Markdown renderer for Copilot answers). Each page has one script in `app/static/js/pages/`. A strict Content-Security-Policy forbids inline scripts, so all behaviour lives in those files. Vendor files were downloaded from jsDelivr and verified against jsDelivr's published SHA-256 hashes (`app/static/vendor/VENDOR_MANIFEST.json`).

## Database architecture

SQLite is the default (a single file in `instance/`, WAL journal mode, foreign keys enforced, 30-second busy timeout); PostgreSQL is supported through `DATABASE_URL` and the `psycopg` driver. The schema is created and evolved only through Alembic migrations (`flask db upgrade`), never `create_all()` in production paths. Chapter 12 describes the data model.

## Data pipeline architecture

[[diagram:pipeline]]

## API integration architecture

Every external provider sits behind an adapter with a uniform output (bars, observations, facts, entries). Adapters share `HttpClient` (`app/integrations/base.py`), which provides connect/read timeouts, retries with exponential backoff for network errors, HTTP 429 and 5xx responses, `Retry-After` support, per-host politeness intervals (e.g. SEC at most ~6 requests per second), a bounded on-disk response cache and typed errors (`MissingCredentials`, `NotEntitled`, `RateLimited`, `ProviderUnavailable`, `InvalidResponse`). Credentials are never written to logs (`redact_url`). Replacing a provider means adding one adapter class; services and the UI do not change.

## AI Copilot architecture

[[diagram:copilot]]

## Machine-learning workflow

[[diagram:ml]]

## Fraud and AML workflow

[[diagram:fincrime]]

## Security architecture

[[diagram:security]]

## How information moves through the platform

1. **Acquire.** A data refresh (button, CLI or setup) runs an adapter, which fetches provider data through `HttpClient`.
2. **Validate and version.** `data_service` validates rows, repairs inconsistent OHLC where safe, counts invalid and duplicate rows, registers a dataset version (SHA-256) and writes an ingestion job with a quality report.
3. **Store.** Rows are upserted in batches with provenance (`source_id`, `ingestion_job_id`); revised provider values (e.g. adjusted closes after a dividend) update existing rows.
4. **Compute.** Services read stored data, call engines and persist results (backtest runs, model versions, predictions, risk reports, alerts, screening results).
5. **Decide.** Analysts review alerts and screening results, open cases, add notes and evidence, and record decisions; every step is written to `audit_events` and, for cases, `case_events`.
6. **Communicate.** Pages, exports and the Copilot read the same stored results, each showing source, as-of date and data nature (genuine, licensed, user-provided or synthetic).

# 5. Complete Technology Stack

Every technology below is installed from a pre-built wheel on Windows with CPython 3.14.6, imported, and exercised by the test suite. Versions are pinned in `requirements-core.txt`, `requirements-ml.txt`, `requirements-dev.txt` and `requirements-production.txt`. Nothing requires a C/C++ compiler, Docker, WSL, a GPU or administrator rights.

## Summary table

| Technology (version) | Role | Where it is used |
|---|---|---|
| Python 3.14.6 | Language and runtime | Entire backend, scripts, tests, documentation builder |
| Flask 3.1.3 (+ Werkzeug 3.1.9, Jinja2 3.1.6) | Web framework, routing, templating | `app/__init__.py`, `app/routes/`, `app/templates/` |
| Flask Blueprints | Modular routing | `auth_bp`, `pages_bp`, `api_bp` (`app/routes/`) |
| SQLAlchemy 2.1.10 + Flask-SQLAlchemy 3.1.1 | ORM, query building, transactions | `app/models/`, every service |
| Alembic 1.20.1 via Flask-Migrate 4.1.0 | Schema migrations | `migrations/`, `manage.py setup`, `preflight` |
| SQLite (stdlib sqlite3) | Default database | `instance/fine_ai.db` |
| PostgreSQL + psycopg 3.3.10 (optional) | Multi-user database | `DATABASE_URL`, `requirements-production.txt` |
| Flask-Login 0.6.3 | Sessions and login state | `app/routes/auth.py`, `app/models/core.py` |
| Flask-WTF 1.3.0 / WTForms 3.3.2 | CSRF protection, login form | `app/extensions.py`, `app/routes/auth.py`, all POST/PUT/PATCH/DELETE |
| Werkzeug security (scrypt) | Password hashing | `User.set_password` |
| python-dotenv 1.2.4 | `.env` configuration loading | `app/config.py` |
| Waitress 3.0.2 | Production WSGI server on Windows | `serve.py`, `run.bat` |
| requests 2.34.2 | HTTP client for providers | `app/integrations/base.py` |
| Anthropic Python SDK 2.22.0 | Claude Messages API | `app/services/copilot_service.py` |
| reportlab 5.1.3 (+ Pillow 13.0.0) | PDF reports and these documents | `app/reporting/pdf.py`, `docs/build/` |
| NumPy 2.5.5, SciPy 1.18.1, scikit-learn 1.10.0, joblib 1.6.0 (optional) | Ensemble ML, anomaly detection, k-means, model persistence | `app/engines/prediction/models.py`, `ml_service`, `fraud_service` |
| Pure-Python numerics (`statistics`, `math`) | Core quantitative, portfolio, risk and fallback ML | `app/engines/` |
| Bootstrap 5.3.9 | Responsive UI components | `app/static/vendor/bootstrap/`, templates |
| Chart.js 4.6.3 | Interactive charts | `app/static/vendor/chartjs/`, `fine.js` |
| Vanilla JavaScript (ES2020) | Page logic, API client | `app/static/js/` |
| pytest 9.2.0, coverage 7.18.0 | Testing and coverage | `tests/`, `verify.bat` |
| Microsoft Edge / Chrome (DevTools Protocol) | Optional browser UI test | `scripts/verification/ui_smoke.py` |
| Gunicorn 27.0.1 (Linux only, optional) | WSGI server for Linux deployments | `requirements-production.txt` |

## Detailed technology rationale

### Python 3.14.6
**What:** the programming language and interpreter. **Why selected:** the user's installed version; the scientific and web ecosystems publish 3.14 wheels; the standard library provides `statistics`, `math`, `sqlite3`, `csv`, `hashlib` and `secrets`, enabling dependency-free core analytics. **Problem solved:** one language for data engineering, analytics, web serving, testing and documentation. **Where:** everywhere. **Communication:** hosts Flask, SQLAlchemy, the SDKs and the engines in one process. **Appropriateness:** readable, testable and widely known by financial technologists. **Limitations:** CPU-bound pure-Python loops are slower than vectorised code; FinE AI bounds data sizes and uses scikit-learn/NumPy where volume demands it.

### Flask 3.1 and Blueprints
**What:** a lightweight WSGI web framework. **Why:** minimal, explicit, mature, works natively on Windows, and integrates cleanly with SQLAlchemy and Jinja2. **Problem solved:** HTTP routing, request/response handling, sessions, templating and CLI integration. **Where:** `app/__init__.py` (factory), `app/routes/` (blueprints `auth`, `pages`, `api` at `/api/v1`). **Communication:** routes call services; services return dictionaries serialised by a custom JSON provider (ISO dates, NaN to null). **Appropriateness:** the application factory pattern makes testing and multiple configurations (development, testing, production) straightforward. **Limitations:** synchronous request model; long jobs therefore run in the background task runner.

### SQLAlchemy 2.1 and Flask-SQLAlchemy
**What:** the Python SQL toolkit and ORM. **Why:** database-agnostic models (SQLite locally, PostgreSQL in deployment), parameterised queries (SQL-injection safety), bulk insert/update for ingestion, pagination. **Where:** `app/models/` and all services (`select()`, `insert()`, `update()`, `db.paginate`). **Communication:** services issue queries through `db.session`; JSON columns use an engine-level serializer that stores dates as ISO strings. **Limitations:** SQLite allows one writer at a time - mitigated with WAL mode, short batch transactions and a busy timeout.

### Alembic / Flask-Migrate
**What:** schema migration tooling. **Why:** reproducible, versioned schema changes and safe upgrades of existing databases. **Where:** `migrations/versions/66e74598ea83_initial_schema.py`; `manage.py setup` and `run.bat` (via `preflight`) apply pending migrations automatically. **Verification:** a test upgrades a fresh database, compares it with the ORM metadata (no differences), downgrades to base and upgrades again. **Limitations:** SQLite needs "batch" migrations for column changes; this is enabled (`render_as_batch=True`).

### SQLite and PostgreSQL
**What:** relational databases. **Why:** SQLite needs no server and ships with Python - ideal for a one-click Windows demo; PostgreSQL is the standard choice for concurrent multi-user deployments. **Where:** `SQLALCHEMY_DATABASE_URI` from `DATABASE_URL`. **Limitations:** PostgreSQL support was verified at driver and dialect level only (no PostgreSQL server was available on the build machine).

### Flask-Login, Flask-WTF and Werkzeug security
**What:** session-based authentication, CSRF protection and password hashing. **Why:** standard, well-reviewed components rather than home-grown cryptography. **Where:** login form and lockout logic (`app/routes/auth.py`), `CSRFProtect` for every state-changing request (forms carry a token; `fine.js` sends the `X-CSRFToken` header), `generate_password_hash` (scrypt with per-password salt). **Limitations:** single-factor authentication; MFA/SSO are future enhancements.

### python-dotenv
Loads `.env` so secrets (API keys, `SECRET_KEY`) never live in source code. `setup.bat` creates `.env` with a random 256-bit `SECRET_KEY`.

### Waitress
**What:** a production-quality pure-Python WSGI server. **Why:** runs natively on Windows (Gunicorn does not), needs no compilation and handles concurrent requests with a thread pool. **Where:** `serve.py` (started by `run.bat`). **Limitations:** for internet-facing deployments place it behind an HTTPS reverse proxy.

### requests and the integration layer
`requests` provides robust HTTP with connection pooling; FinE AI wraps it in `HttpClient` for retries, backoff, throttling, caching and typed errors. Adapters: EODHD, Tiingo, Alpha Vantage, Cboe, EIA (datahub mirror), FRED, U.S. Treasury, Federal Reserve H.10, BLS, World Bank, SEC EDGAR, OFAC, OpenML; plus UCI (bundled) and CSV importers.

### Anthropic Python SDK
**What:** the official client for Claude's Messages API. **Why:** typed responses, built-in retries and timeouts, typed exceptions and access to beta features such as server-side refusal fallbacks. **Where:** `app/services/copilot_service.py`. **Configuration:** `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL` (default `claude-opus-5-5`, verified against Anthropic's documentation during the build), `ANTHROPIC_EFFORT`, `ANTHROPIC_FALLBACKS`. **Communication:** the service sends the question, history, system prompt and tool definitions; Claude requests tools; the service executes allowlisted tools and returns results until Claude answers. **Limitations:** requires network access and the user's own key; usage is billed by Anthropic.

### reportlab and Pillow
Generate all PDF reports (`app/reporting/pdf.py`) and these documents (`docs/build/mdpdf.py`) with tables, charts and vector diagrams. Pillow decodes images for embedding.

### NumPy, SciPy, scikit-learn and joblib (optional)
**What:** numerical arrays, scientific routines and machine-learning algorithms. **Why:** Random Forest, Histogram Gradient Boosting, Isolation Forest and fast k-means are best served by a mature library; NumPy arrays keep 285,000-row training sets memory-efficient. **Where:** `SklearnModel` in `app/engines/prediction/models.py`, `ml_service.py`, `fraud_service.py`; joblib persists models in `instance/models/`. **Fallback:** if these packages are missing or blocked, FinE AI reports the reason and uses its pure-Python ridge, logistic regression (Newton/IRLS), k-means and robust z-score models. **Memory protection:** OpenBLAS/OpenMP/MKL threads are capped (default 2) before NumPy loads, after the build exposed an OpenBLAS allocation failure on a machine with under 1 GB free RAM.

### Pure-Python quantitative core
`app/engines/quantitative/mathx.py` implements descriptive statistics, quantiles identical to NumPy's default, covariance/correlation matrices, Cholesky decomposition, Gaussian elimination, OLS/ridge and drawdown analytics with the standard library. Portfolio optimisation, VaR/ES, stress testing and backtesting build on it, so the most important analytics never depend on native extensions.

### Bootstrap, Chart.js and vanilla JavaScript
Bootstrap supplies the grid, forms and tabs; FinE AI's own stylesheet (`app/static/css/fine.css`) defines the institutional design system (navy rail, dense tables, tabular figures, provenance badges). Chart.js renders line, bar and scatter charts with a validated eight-colour categorical palette, a crosshair tooltip, and a table view for accessibility. All assets are local.

### pytest and coverage
{{tests_total}} automated tests (unit, integration, application, security; {{live_total}} opt-in live-provider tests) ran offline in {{tests_minutes}} on the build machine; coverage measures which code the tests execute. See Chapter 17.

### Evaluated and deliberately not used

| Candidate | Status | Reason |
|---|---|---|
| pandas 3.1.2 | Installed and verified on 3.14.6; removed | No module needed DataFrames; pure-Python engines are lighter and always available. |
| statsmodels 0.15.0 | Installed and verified; removed | OLS/HAR are implemented directly; ARIMA/GARCH were not required. |
| Pydantic (direct use) | Present only as an Anthropic SDK dependency | Request validation uses explicit validators (`app/utilities/http.py`) with precise error messages. |
| Stooq data | Rejected | The endpoint now serves a JavaScript bot challenge; FinE AI does not circumvent access controls. |
| Docker, Node.js, CUDA | Not required | Simplicity and Windows reliability; Docker can be added for deployment later. |
| QuantLib | Not used | Fixed-income pricing was out of scope; first-order duration shocks suffice for stress testing. |
