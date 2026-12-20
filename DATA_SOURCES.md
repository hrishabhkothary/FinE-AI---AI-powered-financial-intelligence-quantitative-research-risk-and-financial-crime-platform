# Data Sources

Generated from the source registry (`app/services/reference.py`) by `docs/build/build_data_docs.py`. The same
registry is shown, with live health checks and record counts, on the **Data Sources** page.

## Principles

- **Genuine data first.** Every module runs on genuine public data wherever it legally exists. Synthetic data is used only
  where real data cannot be published (customer-level transactions) or for offline tests and fallback, and is always
  labelled SYNTHETIC in the database, the interface, exports and Copilot answers.
- **Licences respected.** Only data whose licence permits redistribution is bundled: the UCI German Credit data
  (CC BY 4.0, with attribution, in `data/demo/`). Everything else is fetched at runtime from the official source and is
  never placed in the distributable package.
- **No circumvention.** Sources that block automated access are not scraped (Stooq began serving a bot challenge
  during the build and was dropped).
- **End-of-day, not real-time.** Market data is daily; pages show the provider, the as-of date and retrieval time.
- **No invented values.** If a value is unavailable, the interface and the Copilot say so.

## Registry


### EODHD end-of-day prices

| Field | Value |
|---|---|
| Provider | EODHD (EOD Historical Data) |
| Nature | Genuine public data |
| What it provides | Daily OHLCV with split/dividend-adjusted closes for equities, ETFs, crypto and FX. |
| Official page | https://eodhd.com/financial-apis/api-for-historical-data-and-volumes |
| Licence / terms | Provider terms of service. The provider documents a public 'demo' token for AAPL.US, TSLA.US, VTI.US, AMZN.US, BTC-USD.CC and EURUSD.FOREX. Data is fetched at runtime and never redistributed by FinE AI. |
| Access | REST API (JSON); EODHD_API_KEY optional (demo token otherwise) |
| Credentials | `EODHD_API_KEY` in `.env` (optional) |
| Refresh | Daily after market close |
| Coverage | Demo token: 6 instruments from 2016; with your key: global equities/ETFs/FX/crypto |
| Limitations | End-of-day only (not real-time). Demo token limited to six tickers. Open/high/low are unadjusted; FinE AI rescales them with the adjusted-close factor. |

### Tiingo end-of-day prices

| Field | Value |
|---|---|
| Provider | Tiingo |
| Nature | Licensed - needs your own key |
| What it provides | Daily OHLCV with adjusted prices for US equities and ETFs. |
| Official page | https://www.tiingo.com/documentation/end-of-day |
| Licence / terms | Tiingo terms of use; requires your own (free tier available) API key. |
| Access | REST API (JSON) |
| Credentials | `TIINGO_API_KEY` in `.env` (required) |
| Refresh | Daily |
| Coverage | US equities/ETFs (decades of history) |
| Limitations | Not live-tested in the build (no key available); covered by mocked tests. |

### Alpha Vantage daily prices

| Field | Value |
|---|---|
| Provider | Alpha Vantage |
| Nature | Licensed - needs your own key |
| What it provides | TIME_SERIES_DAILY (unadjusted) OHLCV. |
| Official page | https://www.alphavantage.co/documentation/ |
| Licence / terms | Alpha Vantage terms of service; your own API key required. |
| Access | REST API (JSON) |
| Credentials | `ALPHAVANTAGE_API_KEY` in `.env` (required) |
| Refresh | Daily (free tier is heavily rate-limited) |
| Coverage | Global equities |
| Limitations | Unadjusted prices on this endpoint; free tier allows few calls per day. The public 'demo' key no longer returns data (verified 2026-12-18). Covered by mocked tests only. |

### Cboe VIX index history

| Field | Value |
|---|---|
| Provider | Cboe Global Markets |
| Nature | Genuine public data |
| What it provides | Daily open/high/low/close of the Cboe Volatility Index (VIX). |
| Official page | https://www.cboe.com/tradable_products/vix/vix_historical_data/ |
| Licence / terms | Cboe website terms of use - informational use; fetched at runtime, not redistributed. |
| Access | Official CSV download (no key) |
| Credentials | none |
| Refresh | Daily |
| Coverage | 1990 to latest session |
| Limitations | Index level, not an investable asset. |

### EIA crude oil spot prices

| Field | Value |
|---|---|
| Provider | U.S. EIA via datahub 'oil-prices' package |
| Nature | Genuine public data |
| What it provides | Daily WTI (Cushing) and Brent spot prices. |
| Official page | https://github.com/datasets/oil-prices |
| Licence / terms | EIA data is U.S. public domain; package licensed ODC-PDDL-1.0. |
| Access | CSV over HTTPS (no key) |
| Credentials | none |
| Refresh | Daily/weekly |
| Coverage | 1986 to latest update |
| Limitations | Close-only spot prices; mirror may lag the EIA by a few days. |
| Attribution | Source: U.S. Energy Information Administration (eia.gov). |

### FRED economic & market series

| Field | Value |
|---|---|
| Provider | Federal Reserve Bank of St. Louis |
| Nature | Genuine public data |
| What it provides | Official FRED API (with FRED_API_KEY) or public CSV download (best effort) for index levels such as SP500 and NASDAQ100. |
| Official page | https://fred.stlouisfed.org/docs/api/fred/ |
| Licence / terms | FRED terms of use; copyright varies by series (S&P, Dow Jones, Nasdaq and Cboe series may not be redistributed). |
| Access | REST API with free key, or keyless CSV endpoint |
| Credentials | `FRED_API_KEY` in `.env` (optional) |
| Refresh | Daily |
| Limitations | Keyless CSV access was throttled during the build (2026-12-18) - set FRED_API_KEY for reliable access. |

### U.S. Treasury par yield curve

| Field | Value |
|---|---|
| Provider | U.S. Department of the Treasury |
| Nature | Genuine public data |
| What it provides | Daily par yield curve rates (3M, 2Y, 10Y, 30Y used). |
| Official page | https://home.treasury.gov/resource-center/data-chart-center/interest-rates |
| Licence / terms | U.S. government work - public domain. |
| Access | Official CSV (no key) |
| Credentials | none |
| Refresh | Each business day |
| Coverage | 1990 to latest business day |
| Limitations | Par yields, not total-return prices. |

### Federal Reserve H.10 FX rates

| Field | Value |
|---|---|
| Provider | Board of Governors of the Federal Reserve System |
| Nature | Genuine public data |
| What it provides | Noon buying rates in New York for major currencies. |
| Official page | https://www.federalreserve.gov/releases/h10/ |
| Licence / terms | U.S. government work - public domain. |
| Access | Data Download Program CSV (no key) |
| Credentials | none |
| Refresh | Weekly release of daily rates |
| Limitations | Published with a lag (weekly release). |

### BLS CPI, unemployment and payrolls

| Field | Value |
|---|---|
| Provider | U.S. Bureau of Labor Statistics |
| Nature | Genuine public data |
| What it provides | CPI-U (all items), unemployment rate and total nonfarm payrolls. |
| Official page | https://www.bls.gov/developers/ |
| Licence / terms | U.S. government work - public domain. |
| Access | BLS Public Data API v1 (no key) |
| Credentials | none |
| Refresh | Monthly |
| Limitations | Keyless v1 API: limited daily queries and up to 10 years per request. |

### World Bank GDP growth

| Field | Value |
|---|---|
| Provider | The World Bank |
| Nature | Genuine public data |
| What it provides | U.S. real GDP growth (annual %), indicator NY.GDP.MKTP.KD.ZG. |
| Official page | https://datahelpdesk.worldbank.org/knowledgebase/articles/889392 |
| Licence / terms | CC BY 4.0 |
| Access | Indicators API v2 (no key) |
| Credentials | none |
| Refresh | Annual |
| Limitations | Annual frequency. |
| Attribution | Source: World Bank, World Development Indicators. |

### SEC EDGAR XBRL company facts

| Field | Value |
|---|---|
| Provider | U.S. Securities and Exchange Commission |
| Nature | Genuine public data |
| What it provides | Company profiles (submissions) and XBRL financial statement facts. |
| Official page | https://www.sec.gov/search-filings/edgar-application-programming-interfaces |
| Licence / terms | U.S. government data; SEC fair-access policy applies (declare a User-Agent, <=10 requests/second). |
| Access | data.sec.gov JSON APIs (no key; set SEC_USER_AGENT) |
| Credentials | `SEC_USER_AGENT` in `.env` (optional) |
| Refresh | As companies file |
| Limitations | Only facts with an XBRL 'frame' are stored; tag usage differs between companies. |

### OFAC SDN list

| Field | Value |
|---|---|
| Provider | U.S. Treasury Office of Foreign Assets Control |
| Nature | Genuine public data |
| What it provides | Specially Designated Nationals and Blocked Persons list with aliases. |
| Official page | https://ofac.treasury.gov/specially-designated-nationals-and-blocked-persons-list-sdn-human-readable-lists |
| Licence / terms | U.S. government work - public domain. |
| Access | Sanctions List Service CSV exports (no key) |
| Credentials | none |
| Refresh | Whenever OFAC publishes changes |
| Limitations | Only the SDN list is integrated. Other lists (EU, UK, UN, non-SDN) require additional connectors. A no-hit result is NOT a clearance. |

### Statlog (German Credit Data)

| Field | Value |
|---|---|
| Provider | UCI Machine Learning Repository |
| Nature | Genuine public data |
| What it provides | 1,000 anonymised historical credit applications with good/bad outcome. |
| Official page | https://archive.ics.uci.edu/dataset/144/statlog+german+credit+data |
| Licence / terms | CC BY 4.0 (bundled with attribution) |
| Access | Bundled file data/demo/uci_german_credit (downloadable from UCI) |
| Credentials | none |
| Refresh | Static (1994) |
| Size | 1,000 rows x 20 attributes |
| Limitations | Small, old (1994) and from one bank; amounts in Deutsche Mark. Illustrative only. |
| Attribution | Hofmann, H. (1994). Statlog (German Credit Data). UCI ML Repository. https://doi.org/10.24432/C5NC77 |

### ULB credit-card fraud (OpenML 1597)

| Field | Value |
|---|---|
| Provider | ULB Machine Learning Group via OpenML |
| Nature | Genuine public data |
| What it provides | 284,807 European card transactions (Sept 2013), 492 frauds; PCA features V1-V28. |
| Official page | https://www.openml.org/d/1597 |
| Licence / terms | Listed as 'Public' on OpenML. Cite Dal Pozzolo et al., IEEE CIDM 2015. |
| Access | Download on request (~151 MB ARFF, MD5 verified); never bundled |
| Credentials | none |
| Refresh | Static |
| Size | 284,807 rows, 31 columns |
| Limitations | Features are anonymised PCA components; no account identifiers, so account-behaviour rules do not apply. 'Time' is elapsed seconds - the calendar date shown is an assumed anchor (2013-09-01). |

### FinE AI synthetic transactions

| Field | Value |
|---|---|
| Provider | FinE AI generator (app/integrations/datasets/synthetic.py) |
| Nature | SYNTHETIC (generated, labelled) |
| What it provides | Synthetic customers, accounts and transactions with injected, labelled AML and fraud typologies. |
| Official page | - |
| Licence / terms | Generated locally - no third-party rights. |
| Access | Generated by setup (fixed random seed; dates end on the day setup runs) |
| Credentials | none |
| Refresh | On demand |
| Limitations | SYNTHETIC - not real customers or transactions. Used to test monitoring logic and measure detection quality against known typologies. |

### Offline synthetic price series

| Field | Value |
|---|---|
| Provider | FinE AI generator |
| Nature | SYNTHETIC (generated, labelled) |
| What it provides | Geometric-Brownian-motion OHLCV (symbols prefixed SYN-), created only if setup runs without internet. |
| Official page | - |
| Licence / terms | Generated locally. |
| Access | Generated |
| Credentials | none |
| Limitations | SYNTHETIC - never real market data. |

### User-uploaded price data

| Field | Value |
|---|---|
| Provider | User |
| Nature | User-provided |
| What it provides | OHLCV CSV files uploaded through Data Sources. |
| Official page | - |
| Licence / terms | User's responsibility. |
| Access | CSV upload |
| Credentials | none |

### User-uploaded transactions

| Field | Value |
|---|---|
| Provider | User |
| Nature | User-provided |
| What it provides | Transactions uploaded in the FinE AI CSV template. |
| Official page | - |
| Licence / terms | User's responsibility. |
| Access | CSV upload |
| Credentials | none |

### IBM AMLworld transactions (Kaggle)

| Field | Value |
|---|---|
| Provider | IBM Research (Altman et al., NeurIPS 2023) |
| Nature | SYNTHETIC (generated, labelled) |
| What it provides | Synthetic multi-bank transactions with laundering labels ('HI/LI-Small' etc.). |
| Official page | https://www.kaggle.com/datasets/ealtman2019/ibm-transactions-for-anti-money-laundering-aml |
| Licence / terms | As stated on the Kaggle page - verify before use. Not bundled; download manually and import. |
| Access | Manual Kaggle download + CSV import (format 'ibm_amlworld') |
| Credentials | none |
| Limitations | SYNTHETIC benchmark data produced by a multi-agent simulator. |

### PaySim mobile-money simulation (Kaggle)

| Field | Value |
|---|---|
| Provider | Lopez-Rojas, Elmir & Axelsson (2016) |
| Nature | SYNTHETIC (generated, labelled) |
| What it provides | Synthetic mobile-money transactions with fraud labels. |
| Official page | https://www.kaggle.com/datasets/ealaxi/paysim1 |
| Licence / terms | As stated on the Kaggle page - verify before use. Not bundled; download manually and import. |
| Access | Manual Kaggle download + CSV import (format 'paysim') |
| Credentials | none |
| Limitations | SYNTHETIC - simulated from aggregated real logs; must not be presented as observed banking data. |

## Bundled files

See `data/DATASET_MANIFEST.json` for checksums. `data/demo/uci_german_credit/ATTRIBUTION.md` gives the required citation:
Hofmann, H. (1994). Statlog (German Credit Data) [Dataset]. UCI Machine Learning Repository. https://doi.org/10.24432/C5NC77

## Not bundled, loaded on request

- **ULB credit-card fraud (OpenML 1597).** `python manage.py load-creditcard` downloads the 151 MB ARFF file from OpenML,
  verifies its MD5 checksum and ingests it in batches. Cite: Dal Pozzolo, Caelen, Johnson and Bontempi, "Calibrating
  Probability with Undersampling for Unbalanced Classification", IEEE CIDM 2015.
- **IBM AMLworld and PaySim (Kaggle).** Download them yourself under Kaggle's terms and import them on the Data Sources
  page (formats `ibm_amlworld` and `paysim`). Both are SYNTHETIC research datasets and are labelled as such.

## Your own data

Upload prices (`date, open, high, low, close, adj_close, volume`) or transactions (template in
`app/static/templates/transactions_template.csv`). You are responsible for the rights to data you upload. Every import
produces a data-quality report (rows read, valid, inserted, duplicates, invalid with reasons).
