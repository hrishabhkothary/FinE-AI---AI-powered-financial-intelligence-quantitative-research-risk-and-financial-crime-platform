"""Reference data seeded into every installation (idempotent upserts)."""
from __future__ import annotations

from sqlalchemy import select

from ..engines.aml.rules import DEFAULT_AML_CONFIG, DEFAULT_HIGH_RISK_COUNTRIES
from ..engines.fraud.detector import DEFAULT_FRAUD_CONFIG
from ..extensions import db
from ..integrations.economic_data.providers import MACRO_SERIES_META
from ..models import AppSetting, Asset, DataSource, MacroSeries, Role
from ..security.rbac import ROLES

DATA_SOURCES = [
    dict(key="eodhd", name="EODHD end-of-day prices", provider="EODHD (EOD Historical Data)", category="market",
         description="Daily OHLCV with split/dividend-adjusted closes for equities, ETFs, crypto and FX.",
         url="https://eodhd.com/financial-apis/api-for-historical-data-and-volumes",
         license="Provider terms of service. The provider documents a public 'demo' token for AAPL.US, TSLA.US, VTI.US, "
                 "AMZN.US, BTC-USD.CC and EURUSD.FOREX. Data is fetched at runtime and never redistributed by FinE AI.",
         access_method="REST API (JSON); EODHD_API_KEY optional (demo token otherwise)", data_nature="genuine_public",
         requires_key=False, key_env_var="EODHD_API_KEY", refresh_frequency="Daily after market close",
         coverage="Demo token: 6 instruments from 2016; with your key: global equities/ETFs/FX/crypto",
         limitations="End-of-day only (not real-time). Demo token limited to six tickers. Open/high/low are unadjusted; "
                     "FinE AI rescales them with the adjusted-close factor.", timeliness="end_of_day"),
    dict(key="tiingo", name="Tiingo end-of-day prices", provider="Tiingo", category="market",
         description="Daily OHLCV with adjusted prices for US equities and ETFs.", url="https://www.tiingo.com/documentation/end-of-day",
         license="Tiingo terms of use; requires your own (free tier available) API key.", access_method="REST API (JSON)",
         data_nature="licensed_external", requires_key=True, key_env_var="TIINGO_API_KEY", refresh_frequency="Daily",
         coverage="US equities/ETFs (decades of history)", limitations="Not live-tested in the build (no key available); covered by mocked tests.",
         timeliness="end_of_day"),
    dict(key="alphavantage", name="Alpha Vantage daily prices", provider="Alpha Vantage", category="market",
         description="TIME_SERIES_DAILY (unadjusted) OHLCV.", url="https://www.alphavantage.co/documentation/",
         license="Alpha Vantage terms of service; your own API key required.", access_method="REST API (JSON)",
         data_nature="licensed_external", requires_key=True, key_env_var="ALPHAVANTAGE_API_KEY",
         refresh_frequency="Daily (free tier is heavily rate-limited)", coverage="Global equities",
         limitations="Unadjusted prices on this endpoint; free tier allows few calls per day. The public 'demo' key no longer "
                     "returns data (verified 2026-12-18). Covered by mocked tests only.", timeliness="end_of_day"),
    dict(key="cboe", name="Cboe VIX index history", provider="Cboe Global Markets", category="market",
         description="Daily open/high/low/close of the Cboe Volatility Index (VIX).",
         url="https://www.cboe.com/tradable_products/vix/vix_historical_data/",
         license="Cboe website terms of use - informational use; fetched at runtime, not redistributed.",
         access_method="Official CSV download (no key)", data_nature="genuine_public", requires_key=False,
         refresh_frequency="Daily", coverage="1990 to latest session", limitations="Index level, not an investable asset.",
         timeliness="end_of_day"),
    dict(key="datahub_oil", name="EIA crude oil spot prices", provider="U.S. EIA via datahub 'oil-prices' package",
         category="market", description="Daily WTI (Cushing) and Brent spot prices.",
         url="https://github.com/datasets/oil-prices", license="EIA data is U.S. public domain; package licensed ODC-PDDL-1.0.",
         access_method="CSV over HTTPS (no key)", data_nature="genuine_public", requires_key=False, refresh_frequency="Daily/weekly",
         coverage="1986 to latest update", limitations="Close-only spot prices; mirror may lag the EIA by a few days.",
         attribution="Source: U.S. Energy Information Administration (eia.gov).", timeliness="end_of_day"),
    dict(key="fred", name="FRED economic & market series", provider="Federal Reserve Bank of St. Louis", category="macro",
         description="Official FRED API (with FRED_API_KEY) or public CSV download (best effort) for index levels such as "
                     "SP500 and NASDAQ100.", url="https://fred.stlouisfed.org/docs/api/fred/",
         license="FRED terms of use; copyright varies by series (S&P, Dow Jones, Nasdaq and Cboe series may not be redistributed).",
         access_method="REST API with free key, or keyless CSV endpoint", data_nature="genuine_public", requires_key=False,
         key_env_var="FRED_API_KEY", refresh_frequency="Daily",
         limitations="Keyless CSV access was throttled during the build (2026-12-18) - set FRED_API_KEY for reliable access.",
         timeliness="end_of_day"),
    dict(key="us_treasury", name="U.S. Treasury par yield curve", provider="U.S. Department of the Treasury", category="macro",
         description="Daily par yield curve rates (3M, 2Y, 10Y, 30Y used).",
         url="https://home.treasury.gov/resource-center/data-chart-center/interest-rates",
         license="U.S. government work - public domain.", access_method="Official CSV (no key)", data_nature="genuine_public",
         requires_key=False, refresh_frequency="Each business day", coverage="1990 to latest business day",
         limitations="Par yields, not total-return prices.", timeliness="end_of_day"),
    dict(key="fed_h10", name="Federal Reserve H.10 FX rates", provider="Board of Governors of the Federal Reserve System",
         category="macro", description="Noon buying rates in New York for major currencies.",
         url="https://www.federalreserve.gov/releases/h10/", license="U.S. government work - public domain.",
         access_method="Data Download Program CSV (no key)", data_nature="genuine_public", requires_key=False,
         refresh_frequency="Weekly release of daily rates", limitations="Published with a lag (weekly release).", timeliness="delayed"),
    dict(key="bls", name="BLS CPI, unemployment and payrolls", provider="U.S. Bureau of Labor Statistics", category="macro",
         description="CPI-U (all items), unemployment rate and total nonfarm payrolls.", url="https://www.bls.gov/developers/",
         license="U.S. government work - public domain.", access_method="BLS Public Data API v1 (no key)",
         data_nature="genuine_public", requires_key=False, refresh_frequency="Monthly",
         limitations="Keyless v1 API: limited daily queries and up to 10 years per request.", timeliness="delayed"),
    dict(key="world_bank", name="World Bank GDP growth", provider="The World Bank", category="macro",
         description="U.S. real GDP growth (annual %), indicator NY.GDP.MKTP.KD.ZG.",
         url="https://datahelpdesk.worldbank.org/knowledgebase/articles/889392", license="CC BY 4.0",
         access_method="Indicators API v2 (no key)", data_nature="genuine_public", requires_key=False,
         refresh_frequency="Annual", limitations="Annual frequency.", attribution="Source: World Bank, World Development Indicators.",
         timeliness="historical"),
    dict(key="sec_edgar", name="SEC EDGAR XBRL company facts", provider="U.S. Securities and Exchange Commission",
         category="company", description="Company profiles (submissions) and XBRL financial statement facts.",
         url="https://www.sec.gov/search-filings/edgar-application-programming-interfaces",
         license="U.S. government data; SEC fair-access policy applies (declare a User-Agent, <=10 requests/second).",
         access_method="data.sec.gov JSON APIs (no key; set SEC_USER_AGENT)", data_nature="genuine_public", requires_key=False,
         key_env_var="SEC_USER_AGENT", refresh_frequency="As companies file",
         limitations="Only facts with an XBRL 'frame' are stored; tag usage differs between companies.", timeliness="delayed"),
    dict(key="ofac_sdn", name="OFAC SDN list", provider="U.S. Treasury Office of Foreign Assets Control", category="sanctions",
         description="Specially Designated Nationals and Blocked Persons list with aliases.",
         url="https://ofac.treasury.gov/specially-designated-nationals-and-blocked-persons-list-sdn-human-readable-lists",
         license="U.S. government work - public domain.", access_method="Sanctions List Service CSV exports (no key)",
         data_nature="genuine_public", requires_key=False, refresh_frequency="Whenever OFAC publishes changes",
         limitations="Only the SDN list is integrated. Other lists (EU, UK, UN, non-SDN) require additional connectors. "
                     "A no-hit result is NOT a clearance.", timeliness="delayed"),
    dict(key="uci_german_credit", name="Statlog (German Credit Data)", provider="UCI Machine Learning Repository",
         category="credit", description="1,000 anonymised historical credit applications with good/bad outcome.",
         url="https://archive.ics.uci.edu/dataset/144/statlog+german+credit+data", license="CC BY 4.0 (bundled with attribution)",
         access_method="Bundled file data/demo/uci_german_credit (downloadable from UCI)", data_nature="genuine_public",
         requires_key=False, refresh_frequency="Static (1994)", dataset_size="1,000 rows x 20 attributes",
         limitations="Small, old (1994) and from one bank; amounts in Deutsche Mark. Illustrative only.",
         attribution="Hofmann, H. (1994). Statlog (German Credit Data). UCI ML Repository. https://doi.org/10.24432/C5NC77",
         timeliness="static"),
    dict(key="openml_creditcard", name="ULB credit-card fraud (OpenML 1597)", provider="ULB Machine Learning Group via OpenML",
         category="fraud", description="284,807 European card transactions (Sept 2013), 492 frauds; PCA features V1-V28.",
         url="https://www.openml.org/d/1597", license="Listed as 'Public' on OpenML. Cite Dal Pozzolo et al., IEEE CIDM 2015.",
         access_method="Download on request (~151 MB ARFF, MD5 verified); never bundled", data_nature="genuine_public",
         requires_key=False, refresh_frequency="Static", dataset_size="284,807 rows, 31 columns",
         limitations="Features are anonymised PCA components; no account identifiers, so account-behaviour rules do not apply. "
                     "'Time' is elapsed seconds - the calendar date shown is an assumed anchor (2013-09-01).",
         timeliness="static"),
    dict(key="synthetic_aml", name="FinE AI synthetic transactions", provider="FinE AI generator (app/integrations/datasets/synthetic.py)",
         category="aml", description="Synthetic customers, accounts and transactions with injected, labelled AML and fraud typologies.",
         url="", license="Generated locally - no third-party rights.", access_method="Generated by setup (fixed random seed; dates end on the day setup runs)",
         data_nature="synthetic", requires_key=False, refresh_frequency="On demand",
         limitations="SYNTHETIC - not real customers or transactions. Used to test monitoring logic and measure detection "
                     "quality against known typologies.", timeliness="static"),
    dict(key="synthetic_market", name="Offline synthetic price series", provider="FinE AI generator", category="market",
         description="Geometric-Brownian-motion OHLCV (symbols prefixed SYN-), created only if setup runs without internet.",
         url="", license="Generated locally.", access_method="Generated", data_nature="synthetic", requires_key=False,
         limitations="SYNTHETIC - never real market data.", timeliness="static"),
    dict(key="user_prices", name="User-uploaded price data", provider="User", category="market",
         description="OHLCV CSV files uploaded through Data Sources.", url="", license="User's responsibility.",
         access_method="CSV upload", data_nature="user_provided", requires_key=False, timeliness="historical"),
    dict(key="user_transactions", name="User-uploaded transactions", provider="User", category="aml",
         description="Transactions uploaded in the FinE AI CSV template.", url="", license="User's responsibility.",
         access_method="CSV upload", data_nature="user_provided", requires_key=False, timeliness="historical"),
    dict(key="ibm_amlworld", name="IBM AMLworld transactions (Kaggle)", provider="IBM Research (Altman et al., NeurIPS 2023)",
         category="aml", description="Synthetic multi-bank transactions with laundering labels ('HI/LI-Small' etc.).",
         url="https://www.kaggle.com/datasets/ealtman2019/ibm-transactions-for-anti-money-laundering-aml",
         license="As stated on the Kaggle page - verify before use. Not bundled; download manually and import.",
         access_method="Manual Kaggle download + CSV import (format 'ibm_amlworld')", data_nature="synthetic",
         requires_key=False, limitations="SYNTHETIC benchmark data produced by a multi-agent simulator.", timeliness="static"),
    dict(key="paysim", name="PaySim mobile-money simulation (Kaggle)", provider="Lopez-Rojas, Elmir & Axelsson (2016)",
         category="fraud", description="Synthetic mobile-money transactions with fraud labels.",
         url="https://www.kaggle.com/datasets/ealaxi/paysim1",
         license="As stated on the Kaggle page - verify before use. Not bundled; download manually and import.",
         access_method="Manual Kaggle download + CSV import (format 'paysim')", data_nature="synthetic", requires_key=False,
         limitations="SYNTHETIC - simulated from aggregated real logs; must not be presented as observed banking data.",
         timeliness="static"),
]

# symbol, name, asset_class, sector (project-maintained broad label, not GICS), region, currency,
# provider key, provider symbol, price_type, investable, fx_exposure, duration_years
ASSETS = [
    ("AAPL", "Apple Inc.", "equity", "Technology", "US", "USD", "eodhd", "AAPL.US", "ohlcv", True, 0.0, None),
    ("AMZN", "Amazon.com, Inc.", "equity", "Consumer Discretionary", "US", "USD", "eodhd", "AMZN.US", "ohlcv", True, 0.0, None),
    ("TSLA", "Tesla, Inc.", "equity", "Consumer Discretionary", "US", "USD", "eodhd", "TSLA.US", "ohlcv", True, 0.0, None),
    ("VTI", "Vanguard Total Stock Market ETF", "etf", "Broad Market", "US", "USD", "eodhd", "VTI.US", "ohlcv", True, 0.0, None),
    ("BTC-USD", "Bitcoin / U.S. dollar", "crypto", "Digital Assets", "Global", "USD", "eodhd", "BTC-USD.CC", "ohlcv", True, 0.0, None),
    ("EURUSD", "Euro / U.S. dollar spot", "fx", "Currency", "Europe", "USD", "eodhd", "EURUSD.FOREX", "ohlcv", True, 1.0, None),
    ("VIX", "Cboe Volatility Index", "volatility", "Volatility", "US", "USD", "cboe", "VIX", "ohlcv", False, 0.0, None),
    ("WTI", "WTI crude oil spot (Cushing, OK)", "commodity", "Energy", "US", "USD", "datahub_oil", "wti-daily", "close", False, 0.0, None),
    ("BRENT", "Brent crude oil spot (Europe)", "commodity", "Energy", "Europe", "USD", "datahub_oil", "brent-daily", "close", False, 0.0, None),
    ("SPX", "S&P 500 index level (FRED SP500)", "equity_index", "Broad Market", "US", "USD", "fred", "SP500", "close", False, 0.0, None),
    ("NDX", "NASDAQ-100 index level (FRED NASDAQ100)", "equity_index", "Technology", "US", "USD", "fred", "NASDAQ100", "close", False, 0.0, None),
]

SEC_TICKERS = ["AAPL", "AMZN", "TSLA", "MSFT", "NVDA", "GOOGL", "META", "JPM", "XOM", "JNJ"]

DEFAULT_SETTINGS = {
    "fraud_config": DEFAULT_FRAUD_CONFIG,
    "aml_config": DEFAULT_AML_CONFIG,
    "high_risk_countries": DEFAULT_HIGH_RISK_COUNTRIES,
    "screening_threshold": 0.88,
    "benchmark_symbol": "VTI",
}


def seed_reference() -> dict:
    counts = {"roles": 0, "sources": 0, "assets": 0, "macro_series": 0, "settings": 0}
    for name, label, desc in ROLES:
        r = db.session.execute(select(Role).where(Role.name == name)).scalar_one_or_none()
        if r is None:
            db.session.add(Role(name=name, label=label, description=desc))
            counts["roles"] += 1
        else:
            r.label, r.description = label, desc
    db.session.flush()
    src_ids = {}
    for spec in DATA_SOURCES:
        s = db.session.execute(select(DataSource).where(DataSource.key == spec["key"])).scalar_one_or_none()
        if s is None:
            s = DataSource(**spec)
            db.session.add(s)
            counts["sources"] += 1
        else:
            for k, v in spec.items():
                setattr(s, k, v)
        db.session.flush()
        src_ids[spec["key"]] = s.id
    for (sym, name, ac, sector, region, ccy, prov, psym, ptype, inv, fx, dur) in ASSETS:
        a = db.session.execute(select(Asset).where(Asset.symbol == sym)).scalar_one_or_none()
        if a is None:
            a = Asset(symbol=sym)
            db.session.add(a)
            counts["assets"] += 1
        a.name, a.asset_class, a.sector, a.region, a.currency = name, ac, sector, region, ccy
        a.source_id, a.provider_symbol, a.price_type, a.investable = src_ids[prov], psym, ptype, inv
        a.fx_exposure, a.duration_years = fx, dur
    for code, (title, units, freq, cat, prov) in MACRO_SERIES_META.items():
        m = db.session.execute(select(MacroSeries).where(MacroSeries.code == code)).scalar_one_or_none()
        if m is None:
            m = MacroSeries(code=code)
            db.session.add(m)
            counts["macro_series"] += 1
        m.title, m.units, m.frequency, m.category, m.source_id, m.provider_series = title, units, freq, cat, src_ids[prov], code
    for key, value in DEFAULT_SETTINGS.items():
        if db.session.get(AppSetting, key) is None:
            db.session.add(AppSetting(key=key, value=value))
            counts["settings"] += 1
    db.session.commit()
    return counts
