# Changelog

All notable changes to FinE AI. Versions follow semantic versioning.

## [1.0.0] - 2026-12-18

First complete release.

### Added
- Flask application with 15 pages, a versioned REST API (105 operations, OpenAPI 3.0 generated from routes) and a
  39-table SQLAlchemy data model with Alembic migrations.
- Data layer: source registry with provenance and licences; adapters for EODHD (documented demo token), Tiingo,
  Alpha Vantage, Cboe VIX, U.S. EIA oil prices, FRED, U.S. Treasury yields, Federal Reserve H.10, BLS, World Bank,
  SEC EDGAR XBRL facts and the OFAC SDN list; bundled UCI German Credit data; ULB credit-card fraud download;
  labelled synthetic transaction generator; CSV imports (FinE AI template, IBM AMLworld, PaySim) with quality reports.
- Quantitative research: 11 causal indicators, signal scanner, factor and volatility screens.
- Backtesting: 8 strategies, event-driven engine with next-bar execution, commission, slippage, stop-loss and
  take-profit with gap fills, benchmark comparison, stored and comparable runs.
- Portfolios: model and paper portfolios, average-cost accounting, time-weighted returns; optimisation with five
  methods, bounds and efficient frontier.
- Risk: VaR / Expected Shortfall (historical, parametric, Monte Carlo, bootstrap), risk contributions, beta,
  VaR backtest, 11 stress scenarios, credit PD / grades / ECL.
- Machine learning: model registry, chronological splits with purge gaps, walk-forward validation, baselines,
  permutation importance, PSI drift, prediction tracking; pure-Python models with optional scikit-learn.
- Financial crime: fraud scoring (10 rules + anomaly + supervised model), 9 AML typologies, customer risk scoring,
  OFAC screening with Jaro-Winkler and explicit outcome states, investigation cases with audit trail.
- AI Copilot: Anthropic Claude (default `claude-opus-5-5`) with 21 read-only, permission-checked tools, citations,
  knowledge retrieval over the documentation, refusal and error handling, optional server-side refusal fallback.
- Security: RBAC (5 roles, 19 permissions), scrypt hashing, lockout, CSRF, strict CSP and security headers, rate
  limiting, upload limits, secret redaction, audit events.
- Reports: executive, portfolio, risk, stress, backtest, model, fraud alerts, AML case and data quality (PDF/CSV/JSON).
- Windows scripts (`setup.bat`, `run.bat`, `verify.bat`, PowerShell variants), CLI (`manage.py`), test suite
  (unit, integration, application, security, opt-in live), HTTP and browser smoke tests, PDF documentation and
  interview pack generated from the reference build.
