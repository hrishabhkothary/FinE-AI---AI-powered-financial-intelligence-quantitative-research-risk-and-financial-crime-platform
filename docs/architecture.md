# FinE AI - Developer and Architecture Guide

This guide is for developers who want to understand, change or extend FinE AI. The complete design rationale is in
`docs/FinE_AI_Documentation.pdf` (Chapters 4, 5 and 12).

## 1. Architecture at a glance

```
Browser (Jinja pages + static JS modules, Chart.js)        API clients
          |  session cookie + CSRF token                        |
          v                                                     v
  routes/pages.py   routes/auth.py          routes/api/*  (/api/v1, JSON envelope, @api_permission)
          \______________________  ______________________/
                                 \/
                          services/*          business logic, permissions, transactions, audit
                         /    |     \
            engines/*   integrations/*   reporting/pdf.py
       (pure analytics)  (HTTP adapters,     (ReportLab)
                          dataset loaders)
                                 |
                          models/* (SQLAlchemy, 39 tables)  ->  SQLite (default) / PostgreSQL
                                 |
                          migrations/ (Alembic via Flask-Migrate)
```

Rules that keep the layers clean:

- **Engines** (`app/engines`) are pure functions and small classes: no Flask, no database, no network. They are tested
  against closed-form results and reference libraries.
- **Integrations** (`app/integrations`) turn external formats into plain Python structures and raise typed errors
  (`ProviderUnavailable`, `RateLimited`, `InvalidResponse`, ...). They never write to the database.
- **Services** (`app/services`) own database sessions, validation (`ApiError` with HTTP status), permissions on objects,
  audit events and provenance. Routes call services, never engines or models directly.
- **Routes** stay thin: parse input, call one service, return `ok(data)`.

## 2. Module map

| Path | Responsibility |
|---|---|
| `app/__init__.py` | Application factory: configuration, extensions, logging with secret redaction, security headers, error handlers, blueprints, CLI |
| `app/config.py` | All settings from environment variables / `.env`, read at app creation |
| `app/extensions.py` | SQLAlchemy, Migrate, LoginManager, CSRFProtect instances |
| `app/models/` | `core` (users, roles, audit, settings, reports, Copilot), `data` (sources, jobs, assets, prices, macro, SEC), `finance` (portfolios, backtests, models, risk, credit), `fincrime` (customers, accounts, transactions, alerts, cases, watchlist, screening) |
| `app/engines/quantitative` | `mathx` (statistics, linear algebra, Cholesky), `indicators` (11 causal indicators) |
| `app/engines/backtesting` | `strategies` (8), `engine` (event-driven, next-bar fills, costs, stops), `metrics` |
| `app/engines/portfolio` | `analytics` (positions, P&L, TWR, concentration), `optimizer` (5 methods, bounded simplex projection, frontier) |
| `app/engines/risk` | `var` (4 methods, contributions, beta, VaR backtest), `stress` (11 scenarios), `credit` (PD, grades, ECL) |
| `app/engines/prediction` | `features`, `models` (pure-Python ridge / logistic / k-means / HAR; scikit-learn wrappers), `validation` (chronological split, purge gap, walk-forward), `metrics` (incl. PSI, QLIKE) |
| `app/engines/fraud` | Streaming behavioural features, 10 rules, scoring |
| `app/engines/aml` | 9 typology rules, entity risk scoring |
| `app/engines/screening` | Name normalisation, Jaro-Winkler, token blocking, alias matching |
| `app/integrations/base.py` | `HttpClient`: timeouts, retries with backoff, throttling, disk cache, checksum-verified downloads, URL secret redaction |
| `app/services/tasks.py` | In-process background runner (one heavy task at a time; `sync=True` in CLI and tests) |
| `app/services/copilot_*.py` | Anthropic tool loop, 21 tools, BM25 knowledge retrieval over `docs/` |
| `app/routes/api/` | `markets`, `investment`, `intelligence`, `fincrime`, `platform`; OpenAPI builder in `__init__` |
| `app/static/js/fine.js` | API client (CSRF header), safe DOM helpers, formatting, charts, table views |
| `app/static/js/pages/*.js` | One module per page |
| `app/cli.py` | `manage.py` commands |

## 3. Request lifecycle

1. `before_request`: optional HTTPS redirect, user loaded from the session.
2. Route decorator `@api_permission("perm")` checks authentication (401) and permission (403, audited).
3. Body parsed with `body_json()`; values validated in the service (`v_num`, `v_str`, ... -> 422 with a clear message).
4. Service performs work inside one transaction; failures roll back; an audit event is written for state changes.
5. Response: `{"data": ..., "meta": ...}` via the custom JSON provider (ISO dates, NaN -> null); security headers added
   in `after_request`.

## 4. Conventions

- Python 3.14, standard library first; type hints on public functions; docstrings state units and assumptions.
- No look-ahead: anything computed "at t" may use data up to t only. Add a causality test for new indicators/strategies.
- Never invent a value: return `None` and let the UI show "unavailable".
- Every new external source must be registered in `app/services/reference.py` (`DATA_SOURCES`) with URL, licence,
  access method, limitations and data nature.
- Synthetic data must set `is_synthetic=True` and be labelled in the UI.
- Front end: no inline scripts (CSP), build DOM nodes with `el()` and text content, use `F.api()` for requests.

## 5. How to extend

### Add a technical indicator
1. Implement it in `app/engines/quantitative/indicators.py` (input lists, output list aligned to dates, `None` during warm-up).
2. Register it in `INDICATORS` with label, default parameters and required fields (`close` or `ohlc`).
3. Add known-value and causality tests in `tests/unit/test_quant.py` (the causality test is parametrised over indicators).

### Add a backtesting strategy
1. Subclass `BaseStrategy` in `app/engines/backtesting/strategies.py`: set `key`, `label`, `description`, `params_spec`
   (type, default, min, max) and implement `target_weights(data, p)` returning one `{symbol: weight}` dict per bar,
   using only data up to that bar.
2. Add an instance to `STRATEGIES`. The parametrised test `test_no_lookahead_every_strategy` covers it automatically.
3. It appears automatically on the Strategy Backtesting page and in `GET /api/v1/strategies`.

### Add a data source
1. Write a provider in `app/integrations/...` using `HttpClient` (never `requests` directly) and raise typed errors.
2. Register the source in `DATA_SOURCES` (`app/services/reference.py`) and, for instruments, `ASSETS`.
3. Wire the refresh into `app/services/data_service.py` so it creates an `IngestionJob` with a quality report.
4. Add parser tests with a recorded-format fixture in `tests/integration/test_providers.py`, and an opt-in live test
   marked `@pytest.mark.live`.
5. Regenerate `DATA_SOURCES.md`: `python docs\build\build_data_docs.py`.

### Add a Copilot tool
1. Add a definition to `TOOLS` in `app/services/copilot_tools.py` (name, permission, description, strict JSON schema).
2. Implement its branch in `_dispatch`; return data with `source` and `as_of`; validate and bound every argument.
3. Tools must be read-only. Add tests in `tests/integration/test_copilot_and_migrations.py`.

### Add an API endpoint
1. Add a function to the right module in `app/routes/api/` with `@api_bp.get/post(...)` and `@api_permission(...)`.
   The first docstring line becomes the OpenAPI summary.
2. Put the logic in a service; add rate limiting with `@rate_limit(...)` if it is compute-heavy.
3. Add a test in `tests/application/test_app.py` and regenerate the reference: `python docs\build\build_api_docs.py`.

### Change the database schema
```
.venv\Scripts\flask.exe --app wsgi db migrate -m "describe the change"
.venv\Scripts\flask.exe --app wsgi db upgrade
```
Review the generated file in `migrations/versions/` (SQLite uses batch mode). The migration test upgrades, downgrades and
compares the schema with the models.

## 6. Testing

```
.venv\Scripts\python.exe -m pytest -q                                   offline suite
.venv\Scripts\python.exe -m pytest --live tests\integration\test_live.py real providers
.venv\Scripts\python.exe -m coverage run -m pytest -q && .venv\Scripts\python.exe -m coverage report
.venv\Scripts\python.exe scripts\verification\http_smoke.py              every page and endpoint
.venv\Scripts\python.exe scripts\verification\ui_smoke.py                real browser (server running)
```
Fixtures (`tests/conftest.py`) create a session-wide in-memory database with synthetic prices (`SYN-*`), synthetic
transactions, the bundled credit data and one user per role. External HTTP is replaced by `FakeSession` scripts.

## 7. Documentation build

```
.venv\Scripts\python.exe docs\build\build_api_docs.py     API_DOCUMENTATION.md + docs/api/openapi.json
.venv\Scripts\python.exe docs\build\build_data_docs.py    DATA_SOURCES.md + data/DATASET_MANIFEST.json
.venv\Scripts\python.exe docs\build\build_docs.py --results <folder>   PDF manual + interview pack
```
`build_docs.py` reads the database read-only and the verification result files; it warns when a statement in the
manual no longer matches the data.
