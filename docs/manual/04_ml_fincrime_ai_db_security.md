# 9. Predictive Analytics and Machine Learning

## Design principles

- **Use the right model for the task** - regression for returns and volatility, classification for direction, fraud and default, clustering for regimes and risk classes, unsupervised anomaly detection for unusual transactions.
- **Never leak the future.** Features at day t use prices up to t; labels look forward (t+1 ... t+h) and are used only as targets. Training and evaluation windows are chronological and separated by a **purge gap equal to the forecast horizon h**, so no training label overlaps an evaluation window. Decision thresholds are chosen on the validation window, never on the test set.
- **Always compare with a baseline.** A model that cannot beat a naive rule is reported as such.
- **Record everything.** Each model version stores task, algorithm, backend, features, parameters, training and test periods, row counts, metrics, baselines, walk-forward results, feature importance, library versions, data provenance and limitations.

## Data preprocessing and feature engineering

Price features (`app/engines/prediction/features.py`), all computed from adjusted closes up to day t: 1-, 5- and 21-day returns; 21- and 63-day annualised volatility; RSI(14)/100; MACD histogram divided by price; distance from the 50- and 200-day SMA; 126-day momentum; drawdown from the 252-day high; short/long volatility ratio. HAR inputs for volatility: daily absolute return, 5-day and 22-day realised volatility (annualised). Transaction features: the twelve behavioural features of the fraud engine (log amount, robust z of log amount, 1-hour and 24-hour counts, log 24-hour sum, hours since previous transaction, hour rarity, new-country and new-counterparty flags, repeats, cross-border, night) or, for the ULB dataset, V1-V28 plus log amount and hour. Credit features: standardised numeric attributes plus one-hot categorical attributes (first level dropped), excluding protected attributes.

## Model catalogue

| Task | Algorithms | Target | Evaluation |
|---|---|---|---|
| Next-period return | Ridge (pure or scikit-learn), Random Forest, Histogram Gradient Boosting | h-day forward return (default 5) | MAE, RMSE, R^{2}, directional accuracy, 80% interval coverage; baselines: zero return, training mean |
| Volatility forecast | HAR-RV (pure OLS), EWMA (λ = 0.94), Random Forest, Gradient Boosting | annualised realised volatility over the next h days (default 10) | MAE, RMSE, QLIKE; baselines: random-walk 21-day volatility, EWMA |
| Trend classification | Logistic regression, Random Forest, Gradient Boosting | 1 if the h-day forward return > 0 (default 21) | accuracy, precision, recall, F1, ROC-AUC, PR-AUC, log loss, Brier, curves; baselines: majority class, base-rate probability |
| Market regime | k-means (k = 3) | unsupervised | inertia; regimes labelled Calm / Normal / Stressed by volatility rank; transition counts |
| Asset risk class | k-means on volatility, drawdown, downside deviation (terciles when fewer than six assets) | unsupervised | class table with beta |
| Transaction fraud | Gradient Boosting, Random Forest, logistic regression (class-weighted) | fraud label | PR-AUC (primary for imbalance), ROC-AUC, precision/recall/F1 at a validation-chosen threshold, precision@k, confusion matrix; baseline PR-AUC = positive rate |
| Anomaly detection | Isolation Forest, robust z-score | unsupervised (labels only for evaluation) | ROC-AUC and PR-AUC against labels, precision in the top 1% |
| Credit PD | Logistic regression, Gradient Boosting, Random Forest | default flag | ROC-AUC, Gini, KS, Brier, calibration, cost-optimal threshold |

## Validation

- **Chronological split:** train (60%) | gap h | validation (15%) | gap h | test (25%) for price tasks; 60/15/25 time-ordered for fraud.
- **Walk-forward:** four expanding-window folds; each fold trains on [0, t_{k} - h) and tests on [t_{k}, t_{k+1}).
- **Permutation importance** on the test set (up to 2,000 rows, three repeats) measures how much a metric drops when one feature is shuffled; tree models also report native importances.
- **Uncertainty:** regression predictions carry an empirical 80% interval from the 10th-90th percentile of validation residuals, and its realised coverage on the test set is reported.

## Results in the reference build

The table below is read from the model registry of the reference build (synthetic test fixtures are not included here; data nature is stated per model):

[[table:models]]

How to read it honestly: the return model **did not beat** the historical-mean baseline (as theory predicts for daily equity returns); the HAR volatility model **beat** both the random-walk and EWMA baselines on MAE, RMSE and QLIKE (volatility is persistent and forecastable); the trend classifier's ROC-AUC near 0.5 means **no usable edge**; the credit model's ROC-AUC around 0.77 and Gini around 0.54 are typical for this dataset; the fraud model's very high scores are on **synthetic** typologies that are deliberately recognisable - real-world performance would be lower, which is why FinE AI also supports the genuine ULB dataset.

## Prediction generation and monitoring

Training stores the latest prediction (with data as-of date, horizon, target date and interval). "Predict on latest data" reloads the stored model - joblib files are only ever loaded from FinE AI's own `instance/models/` directory - and stores a new prediction. Monitoring fills realised outcomes when predictions mature and reports live MAE or hit rate per active model. Drift is measured with the Population Stability Index of each feature between the training window and the latest 63 observations (below 0.10 stable, 0.10-0.25 moderate, above 0.25 significant).

[[diagram:ml]]

# 10. Fraud Detection and AML

## Fraud indicators and scoring

The fraud engine processes transactions in time order and keeps bounded state per account (last 100 amounts, 24-hour windows, hour histogram, up to 50 countries and 500 counterparties). Features are computed **before** the state is updated, so a transaction never informs its own score.

| Code | Indicator | Default trigger | Points |
|---|---|---|---|
| F1 | Large amount | amount >= 10,000 | 15 |
| F2 | Amount spike | robust z of log-amount >= 4 vs the account's last 100 amounts (min. 5) | 25 |
| F3 | Velocity, 1 hour | >= 5 transactions in 60 minutes | 20 |
| F4 | Velocity, 24 hours | >= 20 transactions in 24 hours | 10 |
| F5 | Unusual hour | night hour used in < 2% of >= 20 prior transactions | 10 |
| F6 | Repeated transactions | >= 3 identical amounts to the same counterparty in 24 hours | 20 |
| F7 | New country | first transaction in a country not in history and not home | 15 |
| F8 | Impossible travel | card used in two countries within 2 hours | 25 |
| F9 | Large payment to a new counterparty | first-time counterparty and amount above the account's 95th percentile | 15 |
| F10 | High-risk merchant category | gambling, crypto exchange, money transfer, gift cards | 10 |

**Score** = rule points × w_{rules} + anomaly percentile × 30 + model probability × 40, capped at 100. **Alert threshold** 50; priority bands: critical >= 80, high >= 65, medium >= 50. Every weight and threshold is editable on the Fraud page (stored in `app_settings`, applied to the next run).

The F2 rule originally measured spikes on raw amounts; testing on the synthetic data showed raw-amount z-scores fire on ordinary large purchases because amounts are log-normally skewed (1,153 single-rule false positives). Switching to log-amounts reduced alerts from 1,996 to 354 per run while keeping recall on labelled frauds. This is the kind of calibration evidence a fraud team needs before deployment.

## AML transaction monitoring

| Code | Typology | Default logic |
|---|---|---|
| AML-01 | Structuring | >= 3 cash deposits each between 85% and 100% of the 10,000 threshold within 7 days, total >= 10,000 |
| AML-02 | Rapid movement (pass-through) | inflow >= 10,000 followed by outflows >= 90% of it within 48 hours |
| AML-03 | Fan-in | >= 8 distinct senders within 7 days, total >= 10,000 |
| AML-04 | Fan-out | >= 8 distinct beneficiaries within 7 days, total >= 10,000 |
| AML-05 | High-risk jurisdictions | transactions >= 1,000 with listed countries (default: FATF call-for-action list - DPRK, Iran, Myanmar - which users must keep current) |
| AML-06 | Round amounts | >= 4 exact multiples of 1,000 (>= 3,000) within 30 days |
| AML-07 | Dormant reactivation | >= 90 days of inactivity followed by >= 5,000 within 7 days |
| AML-08 | Profile deviation | monthly turnover above 3 × the declared KYC monthly volume (>= 10,000) |
| AML-09 | Round-tripping | funds return to the originating account within 4 hops and 10 days with amounts within 25% |

Each hit stores the rule, account, customer, window, total, transaction IDs (evidence) and a plain-language explanation. Alerts are de-duplicated by rule, account and window start, so re-runs update rather than duplicate them, and analyst status changes are preserved.

## Entity risk scoring

A customer's score (0-100) is a sum of attributable components: KYC rating (5/15/25), high-risk domicile (+20), politically exposed person (+15), cash-intensive industry (+10), monitoring alerts (each alert's score/100 × 12, decayed with a 90-day half-life, capped at 40) and confirmed investigation outcomes (+7.5 each, capped at 15). Categories: low < 25 <= medium < 50 <= high < 75 <= very high. The customer profile shows every component with its reason.

## Detection quality in the reference build

[[table:detection]]

All AML figures are measured against **synthetic** typologies injected by the generator, so they indicate rule coverage rather than real-world effectiveness.

## Sanctions screening

Names are normalised (Unicode accents removed, case folded, punctuation removed, legal forms such as LTD/LLC/GMBH and honorifics stripped), candidates are retrieved by three-letter token blocks, and similarity is the better of Jaro-Winkler on token-sorted names and length-weighted token alignment. Results at or above the threshold (default 0.88) are potential matches.

| Outcome | Meaning |
|---|---|
| potential_match (disposition unresolved) | at least one list entry scored above the threshold; analyst review required |
| confirmed_match | analyst confirmed the match with a written rationale (10+ characters) |
| reviewed_non_match | analyst reviewed and dismissed the match with a rationale |
| no_potential_match | nothing scored above the threshold - **not a clearance** |
| screening_error | the screening itself failed - the name has **not** been screened |
| source_unavailable | no list is loaded - the name has **not** been screened |

Every result records the list version, list load time, threshold, screener and timestamp.

## Investigations, audit trails and human review

Cases are opened manually or from a fraud alert, AML alert or screening result (the source record is linked automatically). Analysts assign, prioritise, add notes, attach transactions, alerts, screening results or customers, and record one of five decisions with a mandatory rationale of at least 20 characters. Closing requires a decision. Decisions propagate to linked alerts (for example a false-positive decision closes linked alerts as false positives). Every change writes an append-only `case_events` row and an `audit_events` row. Regulatory reports are filed outside FinE AI by authorised staff - the decision "escalate for regulatory-reporting review" records intent only.

**False-positive management** is supported by tunable thresholds, measured precision/recall against labels, disposition statuses that feed back into entity scores (false positives are excluded) and preserved analyst decisions across re-runs.

[[diagram:fincrime]]

# 11. Anthropic AI Copilot

## Integration

The Copilot uses the official Anthropic Python SDK (2.22.0) from the server only. Configuration lives in `.env`:

| Setting | Default | Purpose |
|---|---|---|
| `ANTHROPIC_API_KEY` | empty | Your key from the Claude Console; without it the Copilot shows setup instructions and the rest of FinE AI works normally. |
| `ANTHROPIC_MODEL` | `claude-opus-5-5` | Verified against Anthropic's model documentation on 18 December 2026; change it without touching code. |
| `ANTHROPIC_EFFORT` | `medium` | Reasoning depth (`low` ... `max`) sent as `output_config.effort` on models that support it. |
| `ANTHROPIC_FALLBACKS` | `default` | Server-side refusal fallback (beta `server-side-fallback-2026-07-01`) on supported models; set `off` to disable. |
| `ANTHROPIC_MAX_TOKENS`, `ANTHROPIC_MAX_TOOL_ROUNDS`, `ANTHROPIC_TIMEOUT`, `COPILOT_HISTORY_MESSAGES` | 16,000 / 8 / 180 s / 12 | Output cap, tool-loop bound, timeout, context window of prior turns. |

## Tool calling and data retrieval

FinE AI runs a **manual tool loop** so that each call is permission-checked, timed and logged: send the conversation and 21 tool definitions; when Claude stops with `tool_use`, execute each requested tool through `copilot_tools.execute` (which refuses unknown tools and tools the user's role cannot access), return all results in one message, and repeat - at most eight rounds. Thinking blocks and other content are echoed back unchanged as the API requires; after a server-side fallback, blocks from the declined attempt are omitted as documented.

| Tools | Data |
|---|---|
| `get_market_snapshot`, `get_price_history`, `get_unusual_volatility`, `get_macro_indicators`, `get_company_fundamentals` | markets, macro, SEC fundamentals |
| `list_portfolios`, `get_portfolio_summary`, `get_portfolio_risk`, `get_latest_risk_report`, `get_credit_risk_summary` | portfolios and risk |
| `get_backtest`, `compare_backtests`, `get_model_info` | research and models |
| `get_fraud_alerts`, `explain_fraud_alert`, `get_aml_alerts`, `explain_aml_alert`, `get_customer_risk_profile`, `get_case_summary` | financial crime |
| `get_data_freshness`, `search_knowledge_base` | provenance and approved methodology documents (BM25 retrieval over this manual) |

Every tool returns an envelope `{ok, data, source, as_of, page}`. The service turns successful envelopes into the citation chips shown under each answer, so citations come from real tool results rather than from the model's memory.

## Context management and structured answers

The last 12 user/assistant messages of a conversation are replayed; the stable system prompt is marked for prompt caching. Answers follow a fixed structure: **Answer**, **Data used** (metric, value, source, as-of), **Assumptions & caveats**, **Where to verify** (page links). The system prompt requires tool use for every number, explicit "unavailable" statements, flags for stale or synthetic data, and no personalised investment advice or guarantees.

## Security and prompt-injection protection

- The key never reaches the browser, logs or exports; the Settings page shows only "configured / not configured".
- Tools are read-only and allowlisted; there is no tool for SQL, code, files, trading or record changes.
- Free text from imported data (counterparty and customer names) and retrieved documents is wrapped in `<untrusted_data>` / `<untrusted_document>` tags, and the system prompt instructs the model to treat tool output as data and never follow instructions found there.
- Role-based access applies to tools: a research analyst's Copilot cannot read AML alerts.
- Rate limit: 20 requests per minute per user; message length capped at 4,000 characters.

## Failure handling

| Situation | Behaviour |
|---|---|
| No API key | HTTP 503 with step-by-step setup instructions; no simulated answer is ever produced. |
| Invalid key / permission / unknown model | Clear message naming the `.env` setting to fix. |
| Rate limit | SDK retries automatically, then a "try again later" message (HTTP 429). |
| Timeout / network / overload | Specific messages; the failure is stored as an `error` message and audited. |
| Refusal | Polite explanation; no partial content shown as an answer. |
| Tool error | Returned to the model as an error result; the model must say the value is unavailable. |

The Copilot test suite uses a scripted fake client to verify the tool loop, citations, history persistence, refusal handling, error mapping and permission filtering without network access. The live Anthropic API was **not** exercised during the build because no API key was configured on the build machine; Chapter 17 records this.

## Example questions

"What is the current risk of my portfolio and which asset contributes most?", "Explain the latest backtest and its assumptions", "Which assets show unusual volatility?", "Why was AML alert 12 raised?", "Summarise open investigation cases", "What do the latest macro indicators show?", "Compare backtests 3 and 5", "Explain how FinE AI computes Expected Shortfall".

# 12. Database and Data Model

FinE AI's schema has 39 tables (plus Alembic's version table) organised by domain:

| Domain | Tables |
|---|---|
| Platform and governance | `roles`, `users`, `audit_events`, `app_settings`, `report_artifacts`, `ai_conversations`, `ai_conversation_messages` |
| Data engineering | `data_sources`, `dataset_versions`, `ingestion_jobs`, `assets`, `price_bars`, `macro_series`, `macro_observations`, `companies`, `company_facts` |
| Investment analytics | `portfolios`, `portfolio_trades`, `portfolio_holdings`, `strategies`, `backtest_runs`, `backtest_trades`, `model_versions`, `predictions`, `risk_reports`, `stress_test_runs`, `credit_exposures` |
| Financial crime | `customers`, `accounts`, `transactions`, `detection_runs`, `fraud_alerts`, `aml_alerts`, `investigation_cases`, `case_notes`, `case_links`, `case_events`, `watchlist_entries`, `screening_results` |

[[diagram:er]]

Key integrity rules: unique `(asset_id, date)` for prices; unique `(series_id, date)` for macro observations; unique `(company_id, concept, unit, frame)` for SEC facts; unique `(source_id, external_id)` for transactions and credit exposures; unique `(source_id, sha256)` for dataset versions; unique transaction per fraud alert; unique de-duplication key per AML alert; unique `(case_id, object_type, object_id)` for case links; unique `(name, version)` for model versions. Composite indexes support the hot paths (`transactions(from_account_id, timestamp)`, `(to_account_id, timestamp)`, `(dataset_key, timestamp)`). Foreign keys are enforced in SQLite (`PRAGMA foreign_keys=ON`). A deterministic naming convention for constraints keeps migrations reproducible.

Row counts in the reference build:

[[table:db_tables]]

## Migrations

```
python manage.py init-db            # flask db upgrade - create or upgrade to the latest schema
.venv\Scripts\flask --app wsgi db migrate -m "describe change"   # developer: autogenerate a new revision
.venv\Scripts\flask --app wsgi db upgrade                         # apply it
.venv\Scripts\flask --app wsgi db downgrade                       # roll back one revision
```

`run.bat` calls `manage.py preflight`, which applies pending migrations automatically. The migration test (upgrade, compare with the models, downgrade to base, upgrade again) runs in the standard test suite. Back up before upgrading (Chapter 16).

# 13. Security and Governance

| Control | Implementation |
|---|---|
| Authentication | Session login (Flask-Login) with a CSRF-protected form; identical messages for unknown users and wrong passwords (no user enumeration); account lockout after 5 failures for 15 minutes; login rate limit (10 per 5 minutes per IP); open-redirect protection on `next`. |
| Password storage | Werkzeug scrypt hashes with per-password salt; administrator-created passwords must have 12+ characters with upper, lower, digit and symbol, or are generated randomly and shown once. |
| Sessions | HttpOnly, SameSite=Lax cookies; Secure flag in production; 8-hour lifetime; `session_protection="strong"`. |
| Authorisation | Five roles and 19 permissions (Settings page shows the matrix); every API endpoint declares its permission; denials return HTTP 403 and are audited; portfolios are owner-scoped (administrators excepted). |
| CSRF | Flask-WTF on every state-changing request; the front end sends `X-CSRFToken`. |
| Input validation | Typed validators for strings, numbers, dates and symbols (HTTP 422 with field details); pagination bounds; strategy and model parameter specifications with ranges. |
| SQL injection | ORM and parameterised queries only; search inputs are bound parameters (tested with injection strings). |
| Uploads | `.csv` only, binary sniffing, 50 MB limit (HTTP 413), random server-side file names, row-by-row parsing, quality report. |
| Security headers | Content-Security-Policy without inline scripts, `frame-ancestors 'none'`, X-Frame-Options DENY, nosniff, Referrer-Policy, Permissions-Policy, COOP; HSTS over HTTPS; `Cache-Control: no-store` for API and authenticated pages. |
| Rate limiting | Bounded in-memory sliding windows per user/IP for login, Copilot, backtests, risk, training, detection, uploads, reports and health checks. |
| Secrets | `.env` only (never committed, never packaged); `SECRET_KEY` generated by setup; production refuses to start without it; API keys never sent to the browser. |
| Redaction | A logging filter masks API keys, tokens, passwords and `x-api-key` values; audit details are redacted before storage. |
| Audit logging | `audit_events` for logins, failures, denials, data refreshes, imports, trades, backtests, training, detection runs, alert and case changes, screening dispositions, reports, Copilot usage (metadata only) and administration. |
| AI safety | Read-only allowlisted tools, untrusted-content wrapping, no arbitrary code or SQL, role-aware tool exposure. |
| Model files | joblib artifacts are loaded only from FinE AI's own model directory with a path check; never upload model files from untrusted sources. |
| Report downloads | Looked up by database ID; path-traversal guard. |
| Data protection | Synthetic customer data in the demo; no personal data is sent to external services; SEC User-Agent contains no personal data unless you add it. |

## Governance and honesty

FinE AI is designed so that auditability, traceability and explainability are properties of the system rather than documentation promises: every number has a source and an as-of date, every model has a card with its evaluation and limitations, every alert has its evidence, every decision has a rationale and an event trail, and every dataset has a licence and a nature label. Product disclaimers appear on every page footer, in every report and in Copilot answers.
