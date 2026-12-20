# 1. Executive Overview

## What is FinE AI?

FinE AI is an integrated, AI-assisted **financial intelligence platform** that brings quantitative research, strategy backtesting, portfolio management and optimisation, market and credit risk analytics, predictive modelling, transaction fraud detection, anti-money-laundering (AML) monitoring, sanctions screening, investigation case management and a data-grounded AI Copilot into one web application with one data model.

It is a portfolio-grade, production-conscious engineering project: a working Flask application with 39 database tables, 105 REST API operations, 15 functional pages, pure-Python analytics engines, optional scikit-learn models, thirteen external data adapters, a reproducible test suite ({{tests_total}} automated tests) and generated documentation. It is **not** a licensed financial institution, a deployed hedge-fund system or a certified banking product, and it has not been used by any real financial institution. It is a research and decision-support tool.

## What does it do?

| Area | What FinE AI does |
|---|---|
| Executive overview | One page of live service outputs: market tiles with source and as-of date, portfolio value and P&L, VaR, strategy signals, model outputs, fraud/AML/case workload, data freshness. |
| Market intelligence | Adjusted daily price history, moving averages, volume, macro series (Treasury yields, CPI, unemployment, payrolls, FX, GDP growth), SEC EDGAR fundamentals, correlation matrix. |
| Quant research | Eleven causal technical indicators, a signal scanner and a cross-sectional factor snapshot. |
| Backtesting | Event-driven engine with next-bar execution, commission, slippage, stop-loss/take-profit, cash constraints, benchmark comparison, 25+ metrics, trade log and run comparison. |
| Portfolios | Model and paper portfolios, average-cost accounting, realised/unrealised P&L, time-weighted returns, allocation, concentration and benchmark statistics. |
| Optimisation | Equal weight, inverse volatility, minimum variance, maximum Sharpe and risk parity with weight bounds and an efficient frontier. |
| Risk | Historical, parametric, Monte Carlo and bootstrap VaR and Expected Shortfall, risk contributions, betas, correlation, VaR back-test, 11 stress scenarios plus custom shocks, stored risk reports, and a credit-risk (PD/LGD/EAD/ECL) module. |
| Predictive intelligence | Eight training workflows (return, volatility, trend, regime, asset risk, fraud, anomaly, credit PD) with chronological purged splits, walk-forward validation, baselines, a model registry, prediction history, monitoring and drift. |
| Fraud detection | Ten explainable behavioural rules, an unsupervised anomaly score and an optional supervised model combined into a 0-100 risk score with prioritised, reviewable alerts. |
| AML monitoring | Nine typology rules (structuring, pass-through, fan-in/out, high-risk jurisdictions, round amounts, dormancy, profile deviation, round-tripping), explainable entity risk scores and customer profiles. |
| Sanctions screening | OFAC SDN list ingestion with aliases, explainable fuzzy matching and explicit outcome states (potential match, confirmed, reviewed non-match, unresolved, screening error, source unavailable). |
| Investigation cases | Case creation from alerts, notes, linked evidence, assignment, decisions with rationale and an append-only event trail. |
| AI Copilot | Anthropic Messages API integration with 21 allowlisted, permission-checked, read-only data tools, citations with as-of dates, and prompt-injection defences. |
| Data engineering | Source registry with licences and limitations, ingestion jobs, data-quality reports, dataset versioning by SHA-256, chunked imports, health checks. |
| Reports | PDF, CSV and JSON exports for nine report types with generation time, sources, assumptions and disclaimers. |

## Why was it developed?

Financial organisations rarely lack tools; they lack **connected** tools. Research, risk, compliance and data teams often run separate systems with different copies of the same data, so numbers disagree, provenance is lost and analysts spend their time reconciling rather than analysing. FinE AI demonstrates how one coherent architecture - a single data model, one service layer and one audit trail - can serve investment research, risk management and financial-crime operations at the same time, and how a large language model can be connected to that platform safely: grounded in the platform's own data, unable to change anything, and honest about uncertainty.

## What type of product is it?

FinE AI is a **decision-support and research platform** in the categories of investment analytics, risk analytics and RegTech (financial-crime compliance tooling). It runs locally on Windows with SQLite and no external services, and it is designed so the same code can be deployed for multiple users behind HTTPS with PostgreSQL (Chapter 16).

## Objective

Provide a credible, end-to-end, explainable financial intelligence workflow - from documented data sources through validated analytics to human decisions - that an engineer can install in minutes, inspect file by file and defend line by line in a technical interview.

## Intended users

| User | Typical use |
|---|---|
| Quantitative / research analysts | Indicators, signal scans, backtests, factor research, optimisation, predictive models. |
| Portfolio and risk analysts | Portfolio P&L and performance, VaR/ES, risk contributions, stress tests, credit ECL, risk reports. |
| Compliance analysts (fraud / AML) | Alert triage, explanations, customer risk profiles, sanctions screening, investigation cases. |
| Data engineers | Source registry, ingestion jobs, data-quality reports, uploads, provider health. |
| Managers / executives | Executive overview and exported reports. |
| Administrators | Users, roles, configuration status, audit log. |
| Technical interviewers / students | A complete reference implementation to review and discuss. |

> **Important.** FinE AI is a research and decision-support tool. Quantitative predictions are uncertain; backtested performance does not guarantee future results; the application never executes real trades or moves money; fraud and AML alerts are leads for human investigation, not proof of wrongdoing; a screening no-hit is not regulatory clearance; data availability and licensing restrictions apply; and nothing in FinE AI substitutes for regulated financial, legal or compliance advice.

# 2. Industry Problems

## Fragmented financial data

Market prices, macro-economic series, company filings, transactions and watchlists arrive from different providers with different formats, calendars, adjustment conventions and licences. When each team copies the data it needs, the same quantity (for example a portfolio's value) is computed in several places with different inputs. Errors surface late - in a client report, an audit or a regulator's question - and provenance ("which source, as of when?") is often impossible to reconstruct.

## Manual financial analysis

Spreadsheets remain the default analytical tool. They are flexible, but they are hard to test, version and audit, and they encourage silent errors such as look-ahead bias, unadjusted prices and copy-pasted formulas. Repetitive manual work also consumes the time analysts should spend on judgement.

## Inefficient quantitative research

Research ideas are cheap; reliable evaluation is expensive. Without a disciplined engine, backtests leak future information, ignore transaction costs, assume impossible fills or omit benchmarks, and produce performance that never materialises live. Each new idea re-implements the same plumbing.

## Portfolio risk management challenges

Risk managers must answer "how much could we lose, why, and under which scenario?" quickly and consistently. That requires aligned return histories, several VaR methodologies (because each makes different assumptions), decomposition of risk by position, stress scenarios and clear documentation of assumptions - and it must use the same positions and prices as the performance reports.

## Uncertainty in investment decisions and market volatility

Markets are noisy and regime-dependent. Volatility clusters, correlations rise in crises and historical averages are poor forecasts. Decision makers need tools that quantify uncertainty honestly (intervals, baselines, walk-forward results) rather than single-number predictions presented as facts.

## Inefficient fraud detection

Rule-only systems generate large volumes of false positives, while opaque models produce scores nobody can explain to a customer, an auditor or a regulator. Fraud teams need layered detection - interpretable rules, anomaly detection and supervised learning - with every alert explained and routed to human review.

## Anti-money-laundering monitoring challenges

Money laundering is designed to look normal. Typologies such as structuring, rapid pass-through, fan-in/fan-out networks and round-tripping are only visible across many transactions, accounts and time windows. Compliance teams must tune thresholds, document their rationale, avoid treating alerts as findings, and keep a complete audit trail of every decision.

## Large-scale transaction analysis

Transaction volumes run to hundreds of thousands or millions of rows. Naive approaches load everything into memory or run row-by-row database queries. Analysis must be chunked, indexed and bounded to remain usable on ordinary hardware.

## Financial investigation workloads

Investigations span alerts, transactions, customer profiles, screening results and notes. When evidence lives in different systems, cases take longer, decisions are inconsistent and the reasoning behind a decision is lost.

## Explainability and data provenance

Regulators, auditors and model-risk teams increasingly require that each number be traceable to its source and that each model be documented, validated and monitored. "The model said so" is not an acceptable explanation.

## Limitations of disconnected systems

Separate research, risk and compliance stacks multiply licences, integrations and security surfaces, and they prevent cross-domain insight - for example, the same customer appearing in both fraud alerts and an AML investigation.

## Why these problems matter today

Data volumes, regulatory expectations (model risk management, operational resilience, AML/CFT obligations) and the speed of markets have all increased, while budgets and skilled staff remain constrained. Large language models add a new opportunity - natural-language access to complex analytics - and a new risk: confident answers that are not grounded in real data. A platform that combines trustworthy data engineering, explainable analytics, human-in-the-loop workflows and a carefully constrained AI assistant addresses all of these at once.

# 3. How FinE AI Solves These Problems

Each module below is described by its problem, methodology, implementation, inputs, processing, outputs, practical value and limitations. All modules use the same database, the same service layer and the same audit log, so a number shown on the dashboard, in an export and in a Copilot answer comes from the same code path.

## Executive Financial Intelligence Dashboard

| Aspect | Detail |
|---|---|
| Problem | Decision makers need a trustworthy summary without reconciling multiple systems. |
| Methodology | Aggregation of live service outputs; nothing is hard-coded. Every market figure carries its source and as-of date. |
| Implementation | `app/services/dashboard_service.py` (aggregation), `app/routes/api/markets.py` (`GET /api/v1/dashboard`), `app/static/js/pages/executive.js` (rendering). |
| Inputs | Stored prices, portfolios and trades, latest stored risk report, strategy signals, model registry, alert and case statistics, data-source registry. |
| Processing | Calls market, portfolio, risk, backtest, ML, fraud, AML and case services; applies RBAC (restricted sections are hidden, not faked). |
| Outputs | KPI tiles, market tiles, growth-of-100 chart vs benchmark, allocation, drawdown, macro panel, signals, predictions, alert charts, model metrics, freshness table. |
| Value | One consistent picture for management, built from the same numbers analysts use. |
| Limitations | End-of-day data, not real-time; VaR shown is the latest stored report. |

## Quantitative Trading and Research Engine

| Aspect | Detail |
|---|---|
| Problem | Research needs reliable indicators and honest strategy evaluation. |
| Methodology | Causal indicators (value at day t uses data up to t only); seven strategies plus buy-and-hold; event-driven simulation with next-bar execution, costs and stops (Chapter 7). |
| Implementation | `app/engines/quantitative/` (`mathx.py`, `indicators.py`), `app/engines/backtesting/` (`strategies.py`, `engine.py`, `metrics.py`), `app/services/backtest_service.py`. |
| Inputs | Split/dividend-adjusted OHLC (close-only series supported with a warning), strategy parameters, capital, costs, stops, benchmark, risk-free rate (U.S. Treasury 3-month yield). |
| Processing | Validate parameters; align instruments on a common calendar; compute target weights; simulate fills, stops, cash and mark-to-market daily; compute metrics; persist run and trades. |
| Outputs | Equity curve vs benchmark, drawdown, trade log, 25+ metrics, assumptions, warnings, data provenance; comparisons of up to six runs; PDF/CSV/JSON exports. |
| Value | Repeatable, auditable research with explicit assumptions; a no-look-ahead guarantee enforced by tests. |
| Limitations | Long-only, no leverage or shorting, no market impact or borrow costs; universe chosen with present-day knowledge (survivorship bias); end-of-day data only. |

Example workflow: an analyst selects *Moving-average crossover* on VTI with 5 bps commission and 5 bps slippage, runs it, compares it with the volatility-adjusted trend strategy on the same instrument, and exports the comparison to PDF for a research meeting.

## Portfolio Management and Investment Intelligence

| Aspect | Detail |
|---|---|
| Problem | Positions, P&L and performance must be correct and consistent with risk reporting. |
| Methodology | Average-cost accounting; holdings-based time-weighted returns (cash flows excluded); allocation, Herfindahl concentration and diversification statistics; constrained optimisation (Chapter 8). |
| Implementation | `app/engines/portfolio/analytics.py`, `app/engines/portfolio/optimizer.py`, `app/services/portfolio_service.py`. |
| Inputs | Trades (model portfolios) or simulated paper orders, stored prices, benchmark. |
| Processing | Replay trades to derive holdings (rejecting oversells and future dates); value on the benchmark's trading calendar with forward fill; compute returns, allocation, correlations and relative statistics. |
| Outputs | Holdings with P&L, growth-of-100 vs benchmark, period returns, beta/alpha/tracking error, allocation charts, correlation matrix, optimisation weights and efficient frontier. |
| Value | Portfolio facts that reconcile with risk and reporting because they share one code path. |
| Limitations | Single base currency (USD); FX instruments are modelled as price series; paper fills use the latest end-of-day close. |

## Financial Risk Analytics

| Aspect | Detail |
|---|---|
| Problem | Quantify potential losses, their drivers and scenario sensitivity, transparently. |
| Methodology | Historical, parametric (normal), Monte Carlo (correlated normal) and bootstrap VaR/ES; Euler risk contributions; betas; VaR exception back-test; stress scenarios (beta-scaled market falls, volatility/correlation shocks, duration and empirical rate sensitivities, FX, sector, asset class, concentration, custom, worst historical window); PD/LGD/EAD/ECL credit analytics. |
| Implementation | `app/engines/risk/var.py`, `stress.py`, `credit.py`; `app/services/risk_service.py`. |
| Inputs | Current holdings, aligned daily returns (default 252 days), benchmark returns, U.S. Treasury 10-year yield changes, credit exposures. |
| Processing | Apply today's weights to historical returns; compute all measures; decompose risk; replay scenarios; generate rule-based recommendations; store reports. |
| Outputs | VaR/ES table by method, Monte Carlo histogram, contribution chart, correlation heat map, stress P&L by scenario and by position, stored reports, credit ECL by grade. |
| Value | Multiple methods side by side make model risk visible; every report states its assumptions and data freshness. |
| Limitations | Square-root-of-time scaling assumes i.i.d. returns; the normal assumption understates fat tails; stress shocks are first-order and instantaneous; credit PDs come from a small 1994 dataset. |

## Predictive Analytics and Machine Learning

| Aspect | Detail |
|---|---|
| Problem | Forecasting claims are easy to make and hard to validate; leakage produces fake accuracy. |
| Methodology | Task-appropriate models; chronological splits with a purge gap equal to the forecast horizon; validation-set threshold selection; walk-forward folds; naive baselines; permutation importance; PSI drift (Chapter 9). |
| Implementation | `app/engines/prediction/` (`features.py`, `models.py`, `metrics.py`, `validation.py`), `app/services/ml_service.py`. |
| Inputs | Stored prices, transactions (synthetic, imported or ULB research data), UCI German Credit. |
| Processing | Build causal features; train; evaluate on held-out data; persist a versioned model with metrics, baselines, periods, features, library versions and limitations; store predictions; reconcile matured predictions. |
| Outputs | Model registry, model cards, ROC/PR curves, calibration, regimes, asset risk classes, predictions with intervals, live monitoring, drift. |
| Value | Honest evidence: models are always compared with baselines, so "no edge" is visible. |
| Limitations | Daily returns are close to unpredictable; synthetic fraud labels flatter supervised models; regimes are descriptive. |

## Fraud Detection Intelligence

| Aspect | Detail |
|---|---|
| Problem | Catch suspicious transactions early while keeping false positives manageable and every alert explainable. |
| Methodology | Streaming behavioural features per account (bounded memory); ten rules with points; Isolation Forest (or robust z-score) anomaly percentile; optional supervised model; weighted 0-100 score; priority bands. |
| Implementation | `app/engines/fraud/detector.py`, `app/services/fraud_service.py`. |
| Inputs | Transactions in time order, account home countries, an active fraud model for the same dataset and feature schema (optional). |
| Processing | Score each transaction; create or update alerts above the threshold while preserving analyst decisions; evaluate against labels when present. |
| Outputs | Prioritised alerts with indicators, evidence, explanation, account history; precision/recall versus labels; settings form. |
| Value | Layered, explainable detection with human review built in. |
| Limitations | Thresholds are illustrative; ULB data has no account identifiers, so behavioural rules do not apply to it. |

## Anti-Money Laundering Intelligence

| Aspect | Detail |
|---|---|
| Problem | Detect laundering typologies that only appear across accounts and time, with evidence an investigator can use. |
| Methodology | Nine configurable typology rules over per-account time-ordered transactions; deduplicated alerts; recency-weighted, itemised entity risk scores; sanctions screening (Chapter 10). |
| Implementation | `app/engines/aml/rules.py`, `scoring.py`, `app/engines/screening/matching.py`, `app/services/aml_service.py`, `screening_service.py`, `case_service.py`. |
| Inputs | Transactions with originator/beneficiary accounts, customer KYC attributes, high-risk jurisdiction list, OFAC SDN list. |
| Processing | Run rules; create alerts with transaction evidence; re-score every customer; measure recall/precision against labelled synthetic typologies. |
| Outputs | Alerts by rule, customer risk profiles with score components, counterparties and activity, screening results with dispositions, investigation cases with audit trail. |
| Value | Transparent monitoring logic, measurable coverage and a complete evidence-to-decision chain. |
| Limitations | Public customer-level AML data does not exist (privacy law), so monitoring is demonstrated on clearly labelled synthetic data and on importable research datasets; only the OFAC SDN list is integrated. |

## Financial AI Copilot

| Aspect | Detail |
|---|---|
| Problem | Natural-language access to analytics without hallucinated numbers or unsafe actions. |
| Methodology | Server-side Anthropic Messages API; manual tool loop over 21 allowlisted read-only tools; citations from tool results; untrusted-content wrapping; refusal and error handling (Chapter 11). |
| Implementation | `app/services/copilot_service.py`, `copilot_tools.py`, `copilot_knowledge.py`; `app/static/js/pages/copilot.js`. |
| Inputs | User question, conversation history, platform data via tools, approved documents (this manual) via BM25 retrieval. |
| Outputs | Structured answer (Answer / Data used / Assumptions / Where to verify), source chips with as-of dates, tool-call log, token usage. |
| Value | Faster access to the platform's own evidence, with every number traceable. |
| Limitations | Requires the user's own Anthropic API key; answers depend on the data loaded; the assistant cannot act. |

## Financial Data Engineering

| Aspect | Detail |
|---|---|
| Problem | Credibility depends on documented, validated, versioned data. |
| Methodology | Adapter pattern behind a resilient HTTP client; registry of sources with licences and limitations; ingestion jobs; quality reports; SHA-256 dataset versions; idempotent upserts. |
| Implementation | `app/integrations/` and `app/services/data_service.py`. |
| Value | Each record can be traced to a provider, a job and a dataset version; synthetic data is always labelled. |
| Limitations | End-of-day data; some providers need user keys; keyless FRED access is best effort (Chapter 6). |
