# 6. Financial Data Sources and Datasets

## Principles

1. **Genuine data first.** Every analytical module runs on genuine public data wherever such data legally exists. Synthetic data is used only where real data is not publicly available (customer-level AML transactions) or for automated tests and offline fallback, and it is always labelled `SYNTHETIC` in the database (`data_nature`, `is_synthetic`), the UI, exports and Copilot answers.
2. **Licences respected.** Only data whose licence permits redistribution is bundled (UCI German Credit, CC BY 4.0, with attribution). Everything else is fetched at runtime from the official source under its terms and is never placed in the distributable ZIP.
3. **No circumvention.** Sources that block automated access are not scraped. During the build, Stooq began serving a JavaScript bot challenge and was therefore dropped.
4. **Timeliness is explicit.** All market data is end-of-day (delayed), never presented as real-time. The UI shows the provider, as-of date and retrieval time.

## Data-source registry

The registry (`data_sources` table, Data Sources page) records name, provider, description, official URL, licence/terms, access method, credentials, refresh frequency, coverage, size, limitations, attribution, last success, last error, health and record count. Its contents in this build:

[[table:sources]]

## Market data loaded in the reference build

The following instruments were refreshed from their providers during the reference build on {{market_refresh_date}} (counts and dates are read from the database by the documentation builder):

[[table:assets]]

Notes:
- **EODHD demo token.** EODHD documents a public `demo` token valid for AAPL.US, TSLA.US, VTI.US, AMZN.US, BTC-USD.CC and EURUSD.FOREX. FinE AI uses it only for those six symbols and only when no personal key is configured. Prices are split/dividend-adjusted via the provider's adjusted close; FinE AI rescales open/high/low with the same factor so all OHLC fields are consistent.
- **FRED index levels** (S&P 500, NASDAQ-100) require `FRED_API_KEY` for reliable access; the keyless CSV endpoint was throttled during the build and is used on a best-effort basis with a fast failure. Index levels are reference series (not investable).
- **Close-only series** (EIA oil, FRED) have no open/high/low; ATR and intrabar stop logic are disabled for them and the UI says why.

## Economic and macro data

[[table:macro]]

## Company financial information

SEC EDGAR's `company_tickers.json`, `submissions` and XBRL `companyfacts` APIs supply profiles and financial-statement facts for ten large U.S. companies (AAPL, AMZN, TSLA, MSFT, NVDA, GOOGL, META, JPM, XOM, JNJ). Only facts carrying an XBRL `frame` (SEC's de-duplicated value for a calendar period) are stored, preventing double counting of restated comparatives. Derived metrics: net and operating margin, return on equity, liabilities-to-equity and revenue growth. SEC's fair-access policy asks automated clients to declare a descriptive User-Agent with contact details: set `SEC_USER_AGENT` in `.env` (the build used a generic identifier without personal data).

## Fraud and AML datasets

| Dataset | Nature | Size | How FinE AI uses it | Licence / access |
|---|---|---|---|---|
| ULB credit-card fraud (OpenML 1597) | Genuine, anonymised (PCA features V1-V28) | 284,807 transactions, 492 frauds (0.172%), Sept 2013 | Supervised fraud model and anomaly evaluation at realistic imbalance; download on request (151 MB, MD5 verified) | Listed as "Public" on OpenML; cite Dal Pozzolo et al. (2015) |
| FinE AI synthetic transactions | **SYNTHETIC** | Approx. 72,000 transactions, 220 customers, 150 days (default) | AML rules, entity scoring, fraud rules and case workflows with ground-truth typology labels | Generated locally (`app/integrations/datasets/synthetic.py`, seed 42) |
| IBM AMLworld (Kaggle) | **SYNTHETIC** research benchmark | Millions of rows (several variants) | Import via the `ibm_amlworld` CSV format | Download manually from Kaggle; verify the stated licence before use |
| PaySim (Kaggle) | **SYNTHETIC** simulation | Approx. 6.3 million rows | Import via the `paysim` CSV format | Download manually from Kaggle; verify the stated licence before use |
| Your own transactions | User-provided | Up to 2,000,000 rows per import (configurable) | `fine_standard` CSV template | Your responsibility |

The Elliptic Bitcoin dataset was considered; it requires a Kaggle account and models a transaction graph without account-level KYC attributes, so it is listed as a future integration rather than claimed as used.

## Credit data

UCI Statlog (German Credit Data): 1,000 historical credit applications from a German bank, 20 attributes plus a good/bad label (30% bad), CC BY 4.0, DOI 10.24432/C5NC77 - bundled in `data/demo/uci_german_credit/` with `ATTRIBUTION.md`. Attributes encoding protected characteristics (personal status and sex; foreign-worker status) are excluded from model features.

## Sanctions data

The OFAC Specially Designated Nationals list (SDN.CSV + ALT.CSV aliases) from the U.S. Treasury Sanctions List Service - public domain. In the reference build: 19,617 records and 20,229 aliases. Other lists (EU, UK, UN, OFAC non-SDN, PEP and adverse media) are not integrated, which the screening page states explicitly.

## Processing, quality and versioning

- **Batch ingestion:** inserts and updates in batches of 5,000 (`INGEST_BATCH_SIZE`); CSV files are parsed row by row (constant memory).
- **Validation:** required columns, numeric and date parsing, positive prices, OHLC consistency (high >= max(open, close), low <= min(open, close) - repaired when safe), non-negative amounts, plausibility limits.
- **Duplicates:** detected within a file (external ID or row hash) and against the database (unique constraints such as `(asset_id, date)` and `(source_id, external_id)`).
- **Revisions:** existing rows are updated when the provider revises values (adjusted closes change after dividends and splits).
- **Quality reports:** rows read/valid/invalid/duplicate, missing values per column, up to 20 invalid-row examples, date range, outliers (for example day-over-day moves above 50% that suggest unadjusted splits), missing weekdays.
- **Versioning:** each file or payload is hashed (SHA-256) into `dataset_versions`; re-importing an identical file is skipped.

## Integrating institutional datasets

Add an adapter class with a `fetch_daily` / `fetch` method that returns FinE AI's normalised records, register a `DataSource` row (licence, limitations, data nature) in `app/services/reference.py`, and map instruments to the provider symbol. Bloomberg, Refinitiv, ICE, internal data warehouses or core-banking extracts all fit this pattern; licensed data is labelled `licensed_external`.

# 7. Quantitative Trading and Backtesting Methodology

## Indicators

All indicators return a series aligned with the input, `None` during warm-up, and are **causal**: the value at day t depends only on prices up to t. A parametrised unit test truncates the data and checks that earlier values do not change.

| Indicator | Definition |
|---|---|
| Simple moving average | SMA_{t}(n) = (P_{t} + P_{t-1} + ... + P_{t-n+1}) / n |
| Exponential moving average | EMA_{t} = α·P_{t} + (1 - α)·EMA_{t-1}, α = 2/(n + 1), seeded with the first SMA |
| Relative Strength Index | RSI = 100 - 100/(1 + RS), RS = Wilder-smoothed average gain / average loss over n periods |
| MACD | MACD = EMA(12) - EMA(26); signal = EMA(9) of MACD; histogram = MACD - signal |
| Bollinger Bands | middle = SMA(20); bands = middle ± 2σ (population standard deviation of the window); %B and bandwidth |
| True range / ATR | TR_{t} = max(H_{t} - L_{t}, abs(H_{t} - C_{t-1}), abs(L_{t} - C_{t-1})); ATR = Wilder average of TR (requires genuine high/low) |
| Historical volatility | σ_{ann} = stdev(ln(P_{t}/P_{t-1}) over n days) × √252 |
| Momentum / Rate of change | M_{t}(n) = P_{t}/P_{t-n} - 1; ROC = 100 × M |
| Rolling z-score | z_{t} = (P_{t} - mean_{n}) / stdev_{n} |
| On-balance volume | OBV_{t} = OBV_{t-1} ± V_{t} by the sign of the price change |
| Volume z-score | (V_{t} - mean of previous n volumes) / their standard deviation |

## Strategies

| Strategy | Rule (decided at the close of day t) | Key parameters |
|---|---|---|
| Moving-average crossover | Long when SMA(fast) > SMA(slow), otherwise flat | fast 50, slow 200 |
| Time-series momentum | Long when P_{t-skip} / P_{t-skip-lookback} - 1 > threshold | lookback 126, skip 0, threshold 0 |
| Mean reversion (z-score) | Enter when z < -entry_z; exit when z > exit_z | window 20, entry 1.5, exit 0 |
| RSI | Enter when RSI < oversold; exit when RSI > overbought | 14, 30, 70 |
| Bollinger reversion | Enter below the lower band; exit above the middle band | 20, 2.0 |
| Volatility-adjusted trend | If P > SMA(trend): weight = min(max_weight, target_vol / realised vol) | 100, 20, 15%, 1.0 |
| Multi-factor rotation | Every k bars rank assets by z(momentum) - λ·z(volatility), optional trend filter; hold top N equally | 126, 63, 200, λ 0.5, N 2, k 21 |
| Buy and hold | Fully invested from the first bar (benchmark) | - |

## Backtesting engine

The engine (`app/engines/backtesting/engine.py`) is event-driven on daily bars. For each bar i:

1. **Execute** the target weights decided at the close of bar i-1 at bar i's **open** (or at the close for close-only data). Quantities are sized with the close of i-1 - information available at decision time. Sells execute before buys; buys are scaled down if cash is insufficient (cash is never negative; no leverage).
2. **Costs.** Buy fill = open × (1 + slippage); sell fill = open × (1 - slippage); commission = notional × commission rate. Defaults: 5 bps each, per side.
3. **Stops.** Stop-loss and take-profit levels are relative to the average entry price and checked against the bar's low/high; a gap through the level fills at the open; if both levels are touched in one bar the stop is assumed first (conservative). After a stop, the position is not re-entered until the strategy's signal resets to flat.
4. **Mark to market** at the close: equity = cash + Σ quantity × close.
5. **Decide** new target weights from data up to the close of bar i.

**Bias controls.** Look-ahead bias is prevented structurally (decision at t, execution at t+1) and verified by tests for every strategy. Data leakage is avoided because indicators are causal. Survivorship bias exists because the demo universe was chosen today; the engine states this in every run's assumptions. Corporate actions are handled by provider adjustment. Missing observations are handled by aligning multi-asset backtests on the intersection of trading dates. Transaction costs are always applied.

## Performance measures

With daily returns r_{t}, equity E, N trading days and risk-free rate r_{f} (default: latest U.S. Treasury 3-month yield, converted to a daily rate r_{f,d} = (1 + r_{f})^{1/252} - 1):

| Metric | Formula |
|---|---|
| Total return | E_{end}/E_{start} - 1 |
| CAGR | (E_{end}/E_{start})^{365.25/days} - 1 |
| Annualised return (arithmetic) | mean(r) × 252 |
| Annualised volatility | stdev(r) × √252 |
| Sharpe ratio | mean(r - r_{f,d}) / stdev(r - r_{f,d}) × √252 (undefined when the standard deviation is zero) |
| Sortino ratio | mean(r - r_{f,d}) / downside deviation × √252, downside deviation = √(mean(min(0, r - r_{f,d})^{2})) |
| Maximum drawdown | min over t of E_{t} / max_{s<=t} E_{s} - 1, with duration in bars |
| Calmar ratio | CAGR / abs(maximum drawdown) |
| Win rate | winning closed trades / closed trades |
| Profit factor | gross profit / abs(gross loss) |
| Average win / loss | mean P&L of winning / losing trades (net of fees) |
| Exposure | mean of (invested value / equity) |
| Turnover (annualised) | traded notional / average equity / years |
| Beta, alpha, tracking error, information ratio | regression of strategy on benchmark daily returns; alpha = (mean(r_{s} - r_{f,d}) - β·mean(r_{b} - r_{f,d})) × 252 |

**Worked example.** A strategy with mean daily excess return 0.04% and daily standard deviation 1.0% has Sharpe = 0.0004 / 0.01 × √252 = 0.63. If its CAGR is 8.7% and maximum drawdown -35%, Calmar = 0.087 / 0.35 = 0.25. Those CAGR, drawdown and Calmar values are what FinE AI reported for the 50/200-day moving-average crossover on VTI in the reference build; its Sharpe ratio after the risk-free rate was 0.35 versus 0.57 for buy-and-hold - a useful reminder that a simple trend filter reduced exposure but did not beat the benchmark over this period.

**Paper trading.** Paper portfolios simulate orders at the latest stored end-of-day close with a simulated cash balance. No brokerage connection exists; FinE AI never places real orders.

# 8. Portfolio Management and Risk Analytics

## Valuation and accounting

- **Average-cost method.** Buys increase quantity and set avg = (avg × q + price × q_{new} + fees) / (q + q_{new}); sells realise (price - avg) × q_{sold} - fees. Sells larger than the position and future-dated trades are rejected. (A regression test caught and fixed a case where a stale in-session collection could have bypassed this check.)
- **Valuation** uses the latest stored adjusted close; history is valued on the benchmark's trading calendar with forward fill, so weekend-trading assets (crypto) align with equity days.
- **Time-weighted return.** Daily return r_{t} = Σ_{i} q_{i,t-1}·(P_{i,t} - P_{i,t-1}) / V_{t-1}, using the previous day's holdings, so new purchases are cash flows, not performance.
- **Allocation and concentration.** Weights by asset, class, sector and currency; Herfindahl index HHI = Σ w_{i}^{2}; effective number of positions = 1/HHI; diversification ratio = Σ w_{i}σ_{i} / σ_{p}.

## Optimisation

Inputs are annualised historical mean returns μ = 252 × mean(r) and covariance Σ = 252 × S, shrunk toward its diagonal by δ (default 10%): Σ' = (1 - δ)Σ + δ·diag(Σ). Constraints: fully invested (Σ w = 1), long-only, min <= w_{i} <= max.

| Method | Objective |
|---|---|
| Equal weight | w_{i} = 1/n (projected onto the bounds) |
| Inverse volatility | w_{i} ∝ 1/σ_{i} |
| Minimum variance | minimise w'Σw - projected gradient descent, step 1/(2λ_{max}) |
| Mean-variance frontier | maximise μ'w - (γ/2)·w'Σw for γ swept from 1,000 down to 0.03 |
| Maximum Sharpe | best frontier point, refined by projected gradient ascent on (μ'w - r_{f}) / √(w'Σw) |
| Risk parity | equalise risk contributions w_{i}(Σw)_{i} by multiplicative updates |

The projection onto {Σw = 1, lo <= w <= hi} is exact (bisection on the Lagrange multiplier). Unit tests confirm the bounds, that minimum variance is no riskier than equal weight, that risk parity equalises contributions within 1% and that infeasible bounds are rejected. **Limitations stated on every result:** sample means are noisy estimates, not forecasts; no transaction costs or liquidity constraints.

## Market risk

Portfolio returns are computed by applying **today's weights** to the last N aligned daily returns (historical simulation; default N = 252). Confidence c (default 95%), horizon h days:

| Measure | Formula |
|---|---|
| Historical VaR | -quantile(r, 1 - c) × √h (linear-interpolation quantile) |
| Historical ES | -mean(r given r <= quantile) × √h |
| Parametric VaR | -(μh - z_{c}σ√h), z_{c} = Φ^{-1}(c) |
| Parametric ES | -(μh - σ√h·φ(z_{c})/(1 - c)) |
| Monte Carlo VaR/ES | 10,000 correlated draws x = μh + √h·Lz with Cholesky factor L of Σ (seeded, reproducible) |
| Bootstrap VaR/ES | resample daily portfolio returns with replacement and compound over h days |
| Beta | cov(r_{p}, r_{m}) / var(r_{m}) |
| Euler risk contribution | RC_{i} = w_{i}(Σw)_{i}/σ_{p}; percentage = RC_{i}/σ_{p} (sums to 100%) |
| Component VaR | RC_{i} × z_{c} × portfolio value |
| VaR back-test | rolling 250-day historical VaR, exception count vs expected (1 - c) × tests |

**Worked example.** Portfolio value $1,000,000, daily σ = 1.05%, μ ≈ 0, c = 95% (z = 1.645): parametric 1-day VaR = 1.645 × 1.05% × $1,000,000 = $17,272; ES = σ·φ(1.645)/0.05 = 1.05% × 0.1031/0.05 = 2.17%, i.e. $21,650. In the reference build the demo portfolio (about $1.08 million) showed historical VaR 1.67%, parametric 1.69%, bootstrap 1.67% and Monte Carlo 1.70% - agreement across methods is itself useful evidence that the normal approximation is not badly wrong for this portfolio and period.

## Stress testing

| Scenario type | Shock applied to each position |
|---|---|
| Broad market decline | β_{i} × market shock (β estimated against the portfolio benchmark) |
| Volatility shock | P&L 0; VaR recomputed with σ × k and pairwise correlations floored at 0.6 |
| Interest-rate shock | -Duration × Δy for duration-bearing assets; otherwise empirical sensitivity of daily returns to daily changes of the 10-year Treasury yield × Δy |
| Currency movement | USD appreciation m: non-USD exposure e loses e × m/(1 + m) |
| Sector / asset-class decline | shock to matching positions |
| Concentrated exposure | shock to the largest position(s) |
| Custom | user-entered percentage per instrument (bounded -100% to +500%) |
| Historical window | actual asset returns from the worst N-day window for today's portfolio |

## Credit risk

- **PD model:** L2 logistic regression (or gradient boosting / random forest) on the UCI German Credit data; 70/30 stratified split with a fixed seed (the data has no dates, so a time split is impossible); metrics: ROC-AUC, Gini = 2·AUC - 1, Kolmogorov-Smirnov statistic, Brier score, PR-AUC, calibration table and the dataset's documented cost matrix (bad-classified-as-good costs 5, the reverse 1).
- **EAD** = credit amount × CCF (default 100%); **LGD** configurable (default 45%, the Basel foundation-IRB reference for senior unsecured exposures); **ECL** = PD × LGD × EAD.
- **Grades:** G1 (PD < 2%) to G7 (PD >= 50%) - an illustrative internal scale. In the reference build the observed default rate rises monotonically from 0% (G1) to 62% (G7), evidence that the ranking is meaningful.
- **Limitations:** PD is the probability of a "bad" outcome over the loan life, not a calibrated 12-month PD; exposures are scored in-sample for illustration; amounts are in Deutsche Mark; this is not an IFRS 9 / CECL calculation.

## Risk reports

A stored report records metrics, contributions, concentration, all stress results, assumptions, data freshness and rule-based recommendations (concentration above 35%, a single asset above 50% of risk, VaR back-test exceptions above 1.5 times expected, stress losses above 15%, stale prices). Reports can be exported to PDF, CSV or JSON. Estimated risk figures are never presented as guaranteed loss limits.
