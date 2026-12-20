# FinE AI - User Guide

A tour of the 15 pages. What you can see and do depends on your role (see SECURITY.md); pages and buttons you cannot
use are hidden or disabled. Every figure shows its source and as-of date. Market data is end-of-day.

Badges you will see: **Genuine public data**, **Licensed (your key)**, **User-provided** and **SYNTHETIC** (generated
data - never presented as real).

## Overview

### Executive Overview
Headline KPIs for your portfolio, market tiles (price, change, source, as-of date), portfolio versus benchmark, recent
fraud/AML alert counts, open cases and a data-freshness table. Start here each day.

## Markets and research

### Market Intelligence
Choose an instrument and a date range to see price history with moving-average overlays and volume, key statistics,
macro series (Treasury yields, FX, CPI, unemployment, payrolls, GDP growth), SEC fundamentals for U.S. companies and
a correlation heat map across instruments.

### Quant Research
**Indicator lab:** compute SMA, EMA, RSI, MACD, Bollinger Bands, ATR, OBV, volatility and more for one instrument and
chart them. ATR and other high/low-based indicators are only offered when genuine high/low data exists. The **signal
scanner** lists current technical signals across instruments; factor and volatility screens rank instruments.

### Strategy Backtesting
Pick a strategy (SMA crossover, momentum, mean reversion, RSI, Bollinger, volatility-targeted trend, multi-factor,
buy-and-hold), instruments, dates, capital, commission and slippage (basis points) and optional stop-loss / take-profit.
Results show the equity curve against the benchmark, drawdowns, metrics (CAGR, volatility, Sharpe, Sortino, Calmar, maximum
drawdown, win rate, profit factor, turnover, alpha, beta, information ratio), every trade with its fees and the
execution assumptions. Runs are stored and can be compared
and exported.

## Portfolio and risk

### Portfolio Management
Create model or paper-trading portfolios, record trades at stored prices, and see holdings, average cost, realised and
unrealised P&L, allocation, concentration and time-weighted performance versus a benchmark. Paper trades use
simulated cash; no real orders are ever sent.

### Portfolio Optimization
Select instruments, a method (equal weight, inverse volatility, minimum variance, maximum Sharpe, risk parity) and
weight bounds. You get weights, expected return and risk, risk contributions and the efficient frontier, with the
estimation window and assumptions. Save the result as a new model portfolio.

### Risk Analytics
- **Market risk:** VaR and Expected Shortfall by historical, parametric, Monte Carlo and bootstrap methods at your
  confidence and horizon, the loss distribution, risk contributions per position, beta and a VaR backtest.
- **Stress testing:** 11 scenarios (equity declines, volatility shock, rate and FX shocks, sector and crypto shocks,
  largest-position shock, worst historical 20-day window) and custom shocks.
- **Credit risk:** the probability-of-default model on the UCI German Credit data, risk grades, expected credit loss
  (PD x LGD x EAD) and calibration; re-train with your own LGD.
- **Stored risk reports:** previously computed reports.

## Intelligence

### Predictive Intelligence
Train and compare models: return forecast, volatility forecast (HAR), trend classification, market regimes, asset risk
clusters, credit PD, fraud classification and anomaly detection. Each **model card** shows the data and periods, the
chronological split with its purge gap, metrics against baselines, walk-forward results, feature importance, drift
(PSI), library versions and limitations. Generate predictions and record realised outcomes.

### AI Copilot
Ask questions in plain language, for example "Which positions contribute most to my portfolio's volatility?" or
"Explain AML alert 12". The Copilot reads FinE AI data through read-only tools you are allowed to use, shows which
tools it called, and cites sources and dates. It cannot trade, change records, run code or query the database freely.
It needs an Anthropic API key (`ANTHROPIC_API_KEY` in `.env`); without one the page explains how to configure it.

## Financial crime

### Fraud Detection
Run detection over a dataset, then work the prioritised alert queue. An alert shows the score, priority, the rules that
fired with their evidence, the anomaly percentile, the model probability and the account's recent history. Set a
status (new, in review, escalated, closed - confirmed, false positive or inconclusive) with a note, or open a case.
Thresholds and rule weights are editable in **Detection settings**.

### AML Monitoring
- **Alerts:** typology alerts (structuring, rapid movement, fan-in, fan-out, high-risk jurisdictions, round amounts,
  dormant reactivation, profile deviation, round-tripping) with the transactions behind each one.
- **Customer risk:** risk scores with itemised components (KYC rating, jurisdiction, PEP status, industry, alerts,
  case outcomes).
- **Sanctions screening:** screen a name against the OFAC SDN list and its aliases. Outcomes: potential match (needs
  review), no potential match (**not a clearance**), screening error or source unavailable (the name was **not**
  screened).
- **Rules:** enable, disable and tune each typology.

### Investigation Cases
Create a case from an alert or manually, link transactions, customers and alerts, add notes, change status, record a
decision with its rationale and export a case report. The history is append-only.

## Platform

### Data Sources
The registry of every source with provider, licence, access method, limitations, last refresh, record count and a
live health check. Refresh market, macro, SEC and OFAC data; load the bundled credit data; generate synthetic
transactions; download the ULB fraud dataset; upload your own transactions or prices (CSV) and read the data-quality
report for each import.

### Reports and Exports
Generate executive, portfolio, risk, stress, backtest, model, fraud-alert, AML-case and data-quality reports as PDF,
CSV or JSON, and download earlier ones.

### Settings and Administration
Administrators create users, change roles, activate or deactivate accounts, reset passwords (which also unlocks a
locked account), view system information (versions, configured integrations without revealing keys) and search the
audit log.

## Good practice

- Treat alerts and model outputs as leads for a qualified person to review, not as conclusions.
- Check the as-of date before using a number; refresh data when it is stale.
- Use the viewer role for people who only need to read.
- Back up the database regularly (`manage.py backup-db`).
