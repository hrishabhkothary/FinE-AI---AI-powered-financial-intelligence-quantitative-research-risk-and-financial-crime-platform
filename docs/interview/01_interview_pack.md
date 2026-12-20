# 1. How to Use This Pack

This pack prepares you to present FinE AI in a technical interview, a portfolio review or a project demonstration. It contains ready-to-say explanations of different lengths, a timed demo script, a slide outline, likely questions with strong answers, and the design decisions and real problems behind the build.

Keep every statement accurate. Interviewers in finance test for honesty about data, results and scope.

| Say | Avoid |
|---|---|
| "It runs locally on Windows; the deployment guide covers PostgreSQL and HTTPS, but I only tested the local setup." | "It's deployed in production." |
| "Market, macro, SEC and sanctions data are genuine public data; AML transactions are synthetic and labelled as such." | "It detected real money laundering." |
| "The return model didn't beat the historical mean, and the platform reports that." | "The model predicts stock prices." |
| "The Copilot loop was tested with a scripted client; live answers need an Anthropic key." | Showing invented Copilot answers. |
| Describe your own role precisely: what you designed, implemented, reviewed, tested or extended, and which tools (including AI assistants) helped. | Claiming work you did not do, or users and clients the project never had. |

# 2. Elevator Pitch (30 seconds)

> FinE AI is a financial intelligence platform that puts quantitative research, backtesting, portfolio and risk analytics, machine-learning forecasts, fraud detection, anti-money-laundering monitoring, sanctions screening, investigation cases and a data-grounded AI assistant into one auditable web application. It runs on genuine public market and economic data, labels anything synthetic, never fabricates a number, and explains every alert and model result against a baseline. It's built in Python and Flask with a 39-table data model, a 105-operation REST API and {{tests_total}} automated tests.

# 3. Two-Minute Explanation

**The problem.** Banks, asset managers and fintechs run research, risk and financial-crime work in separate tools: spreadsheets for portfolios, scripts for backtests, a vendor box for AML, another for screening, and now chat assistants that can invent numbers. Data is re-keyed between them, results are hard to reproduce, and auditors can't trace a decision back to its evidence.

**What FinE AI does.** One platform and one database cover the chain from data to decision. Market prices, Treasury yields, FX, CPI, SEC fundamentals and the OFAC sanctions list are loaded from official sources with provenance. Analysts research signals, backtest strategies with realistic execution, build and optimise portfolios, measure VaR and Expected Shortfall, run stress tests and credit scoring, and train models that are always compared with a naive baseline. Compliance teams get explainable fraud and AML alerts, sanctions screening with explicit outcome states, and investigation cases with an append-only audit trail.

**The AI part.** The Copilot uses Anthropic's Claude through tool calling: it can only read data through 21 allowlisted, permission-checked tools, cites its sources, says when a value is unavailable, and cannot run code, SQL or trades.

**How it's built.** Flask, SQLAlchemy and Alembic, pure-Python analytics engines with optional scikit-learn, Chart.js front end, Waitress server; one-click Windows setup; {{tests_total}} tests including security tests.

# 4. Five-Minute Explanation

**1. Context (45 s).** Financial institutions need three capabilities that usually live apart: investment research, risk management and financial-crime compliance. All three depend on the same data, and all three are audited. Fragmentation causes inconsistent numbers, slow investigations and model-risk findings.

**2. Approach (60 s).** I designed FinE AI around four principles:
- **Genuine data first, synthetic only where real data cannot legally exist** (customer transactions), always labelled.
- **No look-ahead, no fabricated numbers:** decisions at day t use data up to t, trades fill at t+1; every model is reported against a baseline; missing data is shown as unavailable.
- **Explainability:** each alert lists the rules that fired, the evidence and the score components.
- **Governance built in:** five roles and 19 permissions, CSRF, CSP, rate limiting, secret redaction and an audit trail.

**3. Architecture (60 s).** A layered Flask application: 15 pages and a versioned REST API sit on a service layer; services call pure analytics engines (quant, backtesting, portfolio, risk, prediction, fraud, AML, screening) and integration adapters for 13 external sources; SQLAlchemy persists everything in 39 tables with Alembic migrations. Heavy jobs run in a background runner limited to one at a time, sized for an 8 GB laptop.

**4. Highlights (90 s).**
- Event-driven backtester with commissions, slippage, stop-loss/take-profit gap fills and a no-look-ahead test for every strategy.
- Four VaR methods (historical, parametric, Monte Carlo with Cholesky, bootstrap), Euler risk contributions and 11 stress scenarios.
- Model registry with chronological splits, purge gaps, walk-forward validation, PSI drift and model cards. Example: the HAR volatility model beats random-walk and EWMA baselines, while the return model does not beat the historical mean, and the platform says so.
- Fraud scoring that combines 10 rules, an Isolation Forest anomaly percentile and a supervised model; 9 AML typologies with de-duplicated alerts; Jaro-Winkler sanctions screening over the OFAC list including aliases.
- Copilot: manual tool loop with refusal, pause and error handling; prompt-injection defences by treating tool output as untrusted data.

**5. Results and limits (45 s).** All {{tests_total}} tests are reproducible offline; live provider checks are separate. Limitations I state up front: end-of-day data only, AML evaluation on synthetic typologies, single-node task runner, and the deployment path beyond Windows/SQLite is documented but not exercised.

# 5. Architecture Walkthrough

[[diagram:architecture]]

**How a request flows** (example: "Run a stress test"):

1. The browser calls `POST /api/v1/risk/<portfolio>/stress` with a CSRF token. The page JavaScript never builds HTML from untrusted strings and the CSP blocks inline scripts.
2. The API blueprint checks the session and the `risk:run` permission, validates the JSON body and calls `risk_service.stress`.
3. The service loads holdings and price history through SQLAlchemy, calls the pure `engines/risk/stress.py` functions, and stores a `stress_test_runs` row with parameters and results.
4. An audit event is written; the response uses one JSON envelope (`data`, `meta`, `error`) with ISO dates and `null` for undefined numbers.

**Why layers matter in an interview:** engines are pure functions (easy to test against closed forms), services own transactions and permissions, routes stay thin, and integrations isolate every external format behind typed errors.

# 6. Demo Script (10-15 minutes)

Before the demo: run `run.bat`, sign in as `demo_admin` (password in `instance\DEMO_CREDENTIALS.txt`), open each page once so charts are warm, and keep a second browser profile signed in as `demo_viewer`.

| Time | Page | Do | Say |
|---|---|---|---|
| 0:00 | Login | Sign in. | "Five roles; passwords are scrypt-hashed; five failures lock the account." |
| 0:45 | Executive Overview | Point at tiles and the freshness table. | "Every tile shows its source and as-of date. End-of-day data, labelled as such." |
| 2:00 | Market Intelligence | AAPL, 10-year range, SEC fundamentals, correlation heat map. | "Prices from EODHD's documented demo token; fundamentals straight from SEC XBRL." |
| 3:00 | Quant Research | Indicators on TSLA; signal scanner. | "Indicators are causal - a test proves no value uses future data." |
| 4:00 | Backtesting | 50/200 SMA on VTI, 5 bp commission and slippage; open assumptions. | "Signal at the close, fill at the next open, costs included, and we compare with buy-and-hold." |
| 5:30 | Portfolio + Optimization | Holdings, TWR vs VTI; max-Sharpe with a 40% cap; frontier. | "Exact projection onto the constraint set - weights always respect bounds." |
| 7:00 | Risk Analytics | Four VaR methods, contributions; stress tab; credit tab. | "If the methods disagree, that disagreement is information. Credit uses UCI data and excludes protected attributes." |
| 8:30 | Predictive Intelligence | HAR model card, then the return model. | "One beats its baselines, one doesn't - both are reported honestly." |
| 9:30 | Fraud Detection | Open a critical alert. | "Score = rule points + 30 × anomaly percentile + 40 × model probability. Alerts are leads, not proof." |
| 10:30 | AML Monitoring | Top alert; customer profile; screen "Bank Melli Iran", then a random name. | "Potential match goes to review; 'no potential match' is explicitly not a clearance." |
| 12:00 | Cases | Add a note, link evidence, record a decision. | "Append-only history: who did what, when and why." |
| 13:00 | AI Copilot | With a key: ask about portfolio volatility; show tool calls and citations. Without: show the configuration message. | "The model can only read through permission-checked tools; it can't run SQL or code." |
| 14:00 | Reports, Data Sources | Generate an executive PDF; show licences and health checks. | "Provenance and licence for every dataset." |

**If something fails live:** say what failed and why (for example a provider outage), show the stored result from the last refresh, and point to the source registry's last-error field. Never improvise numbers.

# 7. Presentation Outline (12 slides)

1. Title - FinE AI: one platform for research, risk and financial crime.
2. The problem - fragmented tools, re-keyed data, unexplainable alerts, assistants that invent numbers.
3. Who uses it - quant researcher, portfolio manager, risk analyst, compliance analyst, executive.
4. Principles - genuine data first; no look-ahead; baselines; explainability; governance.
5. Architecture - layers, 13 integrations, 39 tables, 105 API operations.
6. Research and backtesting - execution model, costs, metrics, no-look-ahead test.
7. Portfolio and risk - optimisers, four VaR methods, stress scenarios, credit ECL.
8. Machine learning - registry, purge gaps, walk-forward, baselines, drift.
9. Financial crime - fraud scoring, 9 AML typologies, screening outcomes, cases.
10. AI Copilot - tool use, citations, refusal handling, prompt-injection defences.
11. Quality and security - {{tests_total}} tests, security tests, honest limits.
12. Roadmap - real-time data, task queue, graph analytics, SSO, CI/CD.

# 8. Results to Quote (from the reference build)

These tables are read from the reference build's database when this pack is generated.

[[table:models]]

[[table:detection]]

# 9. Likely Questions and Strong Answers

## Product and domain

**Q: Who is the user and what decision does FinE AI improve?**
A: Three groups. Researchers decide whether a signal or strategy is worth pursuing - FinE AI gives them cost-aware, look-ahead-free backtests. Risk teams decide whether a portfolio is within appetite - VaR, ES, contributions and stress tests. Compliance analysts decide whether activity is suspicious - explainable alerts, screening and a case file that records the decision and its rationale.

**Q: Why combine research, risk and financial crime in one product?**
A: They share data (prices, customers, transactions), the same governance needs (access control, audit, model validation) and often the same people in smaller firms. One data model removes reconciliation and lets an investigator see market context next to a transaction.

**Q: How is this different from a commercial AML system?**
A: It is a research and demonstration platform, not a certified product. The difference I'd emphasise is transparency: every rule, threshold and score component is visible and configurable, and detection quality is measured against labelled data rather than asserted.

## Quantitative research

**Q: How do you prevent look-ahead bias?**
A: Three layers. Indicators use only data up to day t, and a test compares indicator values computed on truncated and full histories. Strategies decide at the close of t and the engine fills at the open of t+1. A test runs every strategy on truncated and full histories and asserts that adding future prices never changes past decisions.

**Q: Why is your Sharpe ratio lower than buy-and-hold for the crossover strategy?**
A: Because trend rules sit in cash during recoveries and pay costs on whipsaws. The platform shows the benchmark beside every run precisely so a strategy is never judged in isolation.

**Q: How do you model costs?**
A: Commission and slippage in basis points on every fill, applied against the trader (buy higher, sell lower). Stops fill at the stop price or at the open if the market gaps through it - the gap test covers that.

## Portfolio and risk

**Q: Historical, parametric or Monte Carlo VaR - which is right?**
A: None is "right"; each embeds assumptions. Historical uses the empirical distribution but only past scenarios; parametric assumes normality; Monte Carlo can model correlation via Cholesky but inherits the covariance estimate; bootstrap resamples history. Showing all four makes model risk visible. The VaR backtest counts exceptions so you can see whether the chosen method under-estimates.

**Q: How do the optimisers enforce weight constraints?**
A: Projected gradient with an exact Euclidean projection onto the bounded simplex (weights sum to one, each between its minimum and maximum). The optimisers reject infeasible bounds up front, for example five assets with a 15% cap.

**Q: What are the limits of your credit model?**
A: The UCI German Credit data is from 1994, small and in Deutsche Mark; the PD is a lifetime "bad" probability, not a calibrated 12-month PD, so this is not an IFRS 9 or CECL calculation. Protected attributes are excluded from features, and ROC-AUC, Gini and KS are reported with a calibration table.

## Machine learning

**Q: Your return model doesn't beat the mean. Isn't that a failure?**
A: It is the expected result for daily equity returns, and reporting it is the point. A platform that only shows winning models encourages overfitting. The volatility model, where persistence makes forecasting feasible, does beat both baselines on MAE, RMSE and QLIKE.

**Q: What is a purge gap and why use it?**
A: With an h-day forward label, the last h training labels overlap the start of the validation window. Removing h observations between windows prevents that leakage. Thresholds are chosen on validation data, and the test window is touched once.

**Q: Why is fraud PR-AUC so high?**
A: The fraud labels are synthetic typologies designed to be recognisable, and the detection run is partly in-sample. I say that explicitly and the platform supports the genuine ULB credit-card data, which is far harder at a 0.17% fraud rate.

**Q: How do you monitor models after deployment?**
A: Each prediction is stored with its target date; refreshing monitoring after that date records the realised value and live accuracy. Population Stability Index compares recent feature distributions with the training period and flags drift.

## Financial crime

**Q: How do you reduce false positives?**
A: By calibrating rules on data and measuring. The amount-spike rule originally used raw amounts; because amounts are log-normal it fired on ordinary large purchases and produced 1,996 alerts in one run. Measuring on log-amounts cut that to 354 alerts while keeping recall on the labelled frauds. Every threshold is configurable and analysts' dispositions are preserved across re-runs.

**Q: Why does sanctions screening return "no potential match" instead of "clear"?**
A: Because a fuzzy match against one list at one threshold cannot clear anyone: transliteration, missing aliases and other lists all matter. The outcome states are potential match, possible match below threshold, no potential match, screening error and source unavailable, and each needs a human decision.

**Q: How are AML alerts made explainable?**
A: Each alert stores the rule, account, window, total, contributing transaction IDs and a sentence explaining why it fired. Customer risk scores are a sum of named components - KYC rating, jurisdiction, PEP status, industry, recency-weighted alerts and case outcomes - so an analyst can see exactly what drives the score.

## AI and LLMs

**Q: How do you stop the Copilot from hallucinating numbers?**
A: It has no numbers of its own. The system prompt requires a tool call for every figure; the 21 tools return data with source and as-of date; if a tool returns nothing the model must say the value is unavailable. The UI shows the tool calls and citations so a user can verify every number.

**Q: How do you handle prompt injection?**
A: Data returned by tools - transaction descriptions, document passages, counterparty names - is wrapped as untrusted content, and the system prompt instructs the model never to follow instructions inside it. More importantly, the tools are read-only and permission-checked, so even a successful injection cannot execute code, SQL or transactions.

**Q: What happens when the API refuses, times out or hits a limit?**
A: The loop checks the stop reason on every turn: tool use continues the loop, a pause continues the turn, a refusal is shown as a refusal, and a max-tokens stop is reported as truncated. SDK exceptions are mapped to clear messages (authentication, rate limit, overload, timeout). Where the model supports it, server-side refusal fallback is enabled and can be switched off with `ANTHROPIC_FALLBACKS=off`. No answer is ever simulated when the API is unavailable.

**Q: Why not let the model write SQL?**
A: Unrestricted SQL breaks least privilege, risks data exfiltration and makes answers hard to audit. Purpose-built tools encode the business logic once, enforce permissions and return provenance.

## Engineering

**Q: Why Flask and not Django or FastAPI?**
A: Flask's application factory and blueprints fit a modular monolith; Jinja templates serve the pages and the same app serves the REST API. Django would bring an ORM and admin I didn't need alongside SQLAlchemy; FastAPI's async model adds little for CPU-bound analytics on a single machine.

**Q: Why pure-Python analytics when NumPy exists?**
A: Two reasons: transparency (each formula is readable and tested against references) and resilience (the platform keeps working if compiled packages are blocked by policy on a locked-down Windows machine). scikit-learn is used when available for ensembles and Isolation Forest, and the code falls back cleanly.

**Q: How does it run on an 8 GB laptop?**
A: Streaming ingestion in batches, capped training rows, one heavy background job at a time, and BLAS thread caps set before NumPy loads - added after an OpenBLAS memory-allocation failure when free memory was low.

**Q: How do you manage schema changes?**
A: Alembic migrations with batch mode for SQLite; a test upgrades, downgrades and re-upgrades, then compares the migrated schema with the models. `run.bat` applies pending migrations automatically before starting.

## Security

**Q: What security controls are implemented?**
A: Role-based access on every page and endpoint; scrypt password hashing with lockout; CSRF tokens; a strict Content-Security-Policy with no inline scripts; secure headers; rate limiting; upload size and type limits; path-traversal-safe downloads; secrets loaded from `.env`, redacted from logs and never sent to the browser; an append-only audit trail. Each has a test.

**Q: What would you add before a real deployment?**
A: SSO with MFA, HTTPS at a reverse proxy, PostgreSQL with backups and restore tests, secrets in a vault, centralised logging, a penetration test and a formal model-validation review.

## Reflection

**Q: What was the hardest bug?**
A: An overselling bug. Adding a trade validated the position using a relationship collection that SQLAlchemy had already loaded, so a second sale in the same session didn't see the first and the oversell check passed. A test caught it; the fix appends the new trade to the loaded collection so validation always sees the current state.

**Q: What would you do differently?**
A: Start with the task queue and PostgreSQL in containers from day one, and build the evaluation set for the Copilot earlier so prompt changes can be measured.

# 10. Design Decisions and Trade-offs

| Decision | Alternatives | Why this choice | Cost accepted |
|---|---|---|---|
| Modular monolith (Flask) | Microservices | One process, one database, simple local install, easy to reason about | Scale-out needs work later (task queue) |
| SQLite by default, PostgreSQL supported | PostgreSQL only | Zero-install demo on Windows; same SQLAlchemy models | SQLite single-writer limits; PostgreSQL path not exercised here |
| Pure-Python engines + optional scikit-learn | NumPy/pandas everywhere | Transparency, tested formulas, works if compiled packages are blocked | Slower on very large data |
| End-of-day data | Real-time feeds | Free, licensed for this use, reproducible | No intraday risk or trading |
| Synthetic AML data, labelled | Real customer data | Real transactions are confidential by law | Detection metrics are indicative only |
| Rules + anomaly + model for fraud | Model only | Explainable, works from day one, robust to drift | More parameters to calibrate |
| Tool-calling Copilot, read-only | Free-form chat or text-to-SQL | Grounded, permission-checked, auditable | Questions outside the tools can't be answered |
| In-process background runner | Celery + Redis | No extra services on a laptop | One heavy job at a time |
| Server-rendered pages + small JS modules | Single-page framework | No build step, strict CSP, fast load | Less client-side interactivity |
| Waitress | Flask dev server, Gunicorn | Production-grade and runs natively on Windows | Gunicorn needed on Linux |

# 11. Real Challenges and How They Were Solved

| Challenge | What happened | Resolution |
|---|---|---|
| Blocked data source | Stooq began serving a JavaScript bot challenge. | Not scraped; replaced by EODHD's documented demo token for six instruments. |
| Throttled source | FRED's keyless CSV endpoint timed out after a first success. | Keyless access is best-effort with fast failure; a free `FRED_API_KEY` uses the official API. |
| Malformed URL | The Federal Reserve's download service rejected percent-encoded slashes. | The query string is built verbatim; transient empty responses are retried. |
| Serialisation | Dates inside JSON columns failed to serialise. | A custom JSON serializer writes ISO dates and stores NaN as null. |
| Overselling | A stale ORM collection let a second sale bypass validation. | Trades are appended to the loaded collection; covered by a test. |
| Infinite ratios | Sharpe/Sortino became infinite on near-constant returns. | Below a variance threshold the ratio is reported as undefined. |
| False positives | 1,996 fraud alerts per run from a raw-amount rule. | Log-amount robust z-scores: 354 alerts, recall on labelled frauds kept. |
| Class imbalance | Gradient boosting's early stopping failed on tiny fraud classes. | Early stopping off; minimum positives per split enforced. |
| Memory | OpenBLAS failed to allocate buffers with under 1 GB free. | Thread caps set before numeric imports; overridable in `.env`. |
| Offline install | Risk analysis failed after an offline setup because the default benchmark (VTI) had no prices; found by installing the package offline in a clean folder, not by unit tests. | Benchmarks without prices are ignored, offline setup uses a synthetic benchmark, and a regression test covers the case. |
| Strict CSP (design constraint) | A Content-Security-Policy without inline scripts rules out inline handlers and script blocks. | All behaviour lives in static JavaScript modules; the browser smoke test reports any CSP violation. |

# 12. Limitations to State Proactively

- End-of-day data only; the EODHD demo token covers six instruments, and index levels need a FRED key.
- AML and fraud detection quality is measured on synthetic typologies.
- The Copilot was verified with a scripted client; live behaviour depends on your Anthropic account and model availability.
- Single-machine design: one heavy background job at a time, in-memory rate limiting, SQLite by default.
- No penetration test, load test or formal accessibility audit has been performed.
- Not investment, legal or compliance advice; not a certified banking product.
