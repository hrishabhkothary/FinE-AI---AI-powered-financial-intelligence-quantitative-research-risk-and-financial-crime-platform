"""Market-data adapters.  Every adapter returns bars as dicts:
``{date, open, high, low, close, adj_close, volume}`` (open/high/low may be None
for close-only series).  Provider-specific quirks stay inside the adapter.
"""
from __future__ import annotations

import csv
import io
from datetime import date, datetime

from ...config import EODHD_DEMO_TICKERS
from ..base import HttpClient, InvalidResponse, MissingCredentials, NotEntitled, ProviderError, RateLimited


def _f(x):
    if x in (None, "", ".", "ND", "NA", "null"):
        return None
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _clean(bars: list[dict]) -> list[dict]:
    """Drop rows without a positive close, sort by date, de-duplicate dates (last wins)."""
    by_date = {}
    for b in bars:
        if b.get("close") is not None and b["close"] > 0:
            by_date[b["date"]] = b
    return [by_date[d] for d in sorted(by_date)]


class EODHDProvider:
    key = "eodhd"
    name = "EODHD end-of-day API"

    def __init__(self, client: HttpClient, api_key: str = "", allow_demo: bool = True):
        self.client, self.api_key, self.allow_demo = client, api_key, allow_demo

    def token_for(self, symbol: str) -> tuple[str, bool]:
        if self.api_key:
            return self.api_key, False
        if self.allow_demo and symbol in EODHD_DEMO_TICKERS:
            return "demo", True
        raise MissingCredentials(f"EODHD_API_KEY is required for {symbol}; the public demo token covers only "
                                 f"{', '.join(EODHD_DEMO_TICKERS)}.", self.key)

    def fetch_daily(self, symbol: str, start: str, end: str | None = None) -> list[dict]:
        token, _ = self.token_for(symbol)
        params = {"api_token": token, "fmt": "json", "from": start}
        if end:
            params["to"] = end
        data, _ = self.client.request(f"https://eodhd.com/api/eod/{symbol}", params=params, expect="json",
                                      provider=self.key, cache_ttl=3600)
        if isinstance(data, dict):
            raise InvalidResponse(f"Unexpected EODHD payload: {str(data)[:160]}", self.key)
        bars = []
        for r in data:
            try:
                d = date.fromisoformat(r["date"])
            except (KeyError, ValueError):
                continue
            bars.append({"date": d, "open": _f(r.get("open")), "high": _f(r.get("high")), "low": _f(r.get("low")),
                         "close": _f(r.get("close")), "adj_close": _f(r.get("adjusted_close")), "volume": _f(r.get("volume"))})
        return _clean(bars)

    def health_check(self) -> str:
        bars = self.fetch_daily("AAPL.US", (date.today().replace(day=1)).isoformat())
        return f"OK - {len(bars)} recent AAPL.US bars" + (" (demo token)" if not self.api_key else "")


class TiingoProvider:
    key = "tiingo"
    name = "Tiingo end-of-day API"

    def __init__(self, client: HttpClient, api_key: str = ""):
        self.client, self.api_key = client, api_key

    def fetch_daily(self, symbol: str, start: str, end: str | None = None) -> list[dict]:
        if not self.api_key:
            raise MissingCredentials("TIINGO_API_KEY is not configured.", self.key)
        params = {"startDate": start, "format": "json"}
        if end:
            params["endDate"] = end
        data, _ = self.client.request(f"https://api.tiingo.com/tiingo/daily/{symbol.lower()}/prices", params=params,
                                      headers={"Authorization": f"Token {self.api_key}", "Content-Type": "application/json"},
                                      expect="json", provider=self.key, cache_ttl=3600)
        if not isinstance(data, list):
            raise InvalidResponse(f"Unexpected Tiingo payload: {str(data)[:160]}", self.key)
        bars = []
        for r in data:
            try:
                d = date.fromisoformat(str(r["date"])[:10])
            except (KeyError, ValueError):
                continue
            bars.append({"date": d, "open": _f(r.get("open")), "high": _f(r.get("high")), "low": _f(r.get("low")),
                         "close": _f(r.get("close")), "adj_close": _f(r.get("adjClose")), "volume": _f(r.get("volume"))})
        return _clean(bars)

    def health_check(self) -> str:
        bars = self.fetch_daily("SPY", date.today().replace(day=1).isoformat())
        return f"OK - {len(bars)} recent SPY bars"


class AlphaVantageProvider:
    key = "alphavantage"
    name = "Alpha Vantage TIME_SERIES_DAILY"

    def __init__(self, client: HttpClient, api_key: str = ""):
        self.client, self.api_key = client, api_key

    def fetch_daily(self, symbol: str, start: str, end: str | None = None) -> list[dict]:
        if not self.api_key:
            raise MissingCredentials("ALPHAVANTAGE_API_KEY is not configured.", self.key)
        data, _ = self.client.request("https://www.alphavantage.co/query",
                                      params={"function": "TIME_SERIES_DAILY", "symbol": symbol, "outputsize": "full",
                                              "apikey": self.api_key}, expect="json", provider=self.key, cache_ttl=3600)
        if "Note" in data:
            raise RateLimited(f"Alpha Vantage: {data['Note'][:160]}", self.key)
        if "Information" in data:
            raise NotEntitled(f"Alpha Vantage: {data['Information'][:200]}", self.key)
        if "Error Message" in data:
            raise InvalidResponse(f"Alpha Vantage: {data['Error Message'][:160]}", self.key)
        series = data.get("Time Series (Daily)")
        if not isinstance(series, dict):
            raise InvalidResponse("Alpha Vantage response has no 'Time Series (Daily)'", self.key)
        start_d = date.fromisoformat(start)
        bars = []
        for ds, r in series.items():
            d = date.fromisoformat(ds)
            if d < start_d:
                continue
            c = _f(r.get("4. close"))
            bars.append({"date": d, "open": _f(r.get("1. open")), "high": _f(r.get("2. high")), "low": _f(r.get("3. low")),
                         "close": c, "adj_close": c, "volume": _f(r.get("5. volume"))})
        return _clean(bars)

    def health_check(self) -> str:
        bars = self.fetch_daily("IBM", date.today().replace(day=1).isoformat())
        return f"OK - {len(bars)} IBM bars"


class CboeProvider:
    """Official Cboe index history CSVs (e.g. VIX).  Columns DATE,OPEN,HIGH,LOW,CLOSE."""
    key = "cboe"
    name = "Cboe index historical data"

    def __init__(self, client: HttpClient):
        self.client = client

    def fetch_daily(self, symbol: str, start: str, end: str | None = None) -> list[dict]:
        text, _ = self.client.request(f"https://cdn.cboe.com/api/global/us_indices/daily_prices/{symbol}_History.csv",
                                      provider=self.key, cache_ttl=3600)
        start_d = date.fromisoformat(start)
        bars = []
        reader = csv.DictReader(io.StringIO(text))
        if not reader.fieldnames or "DATE" not in reader.fieldnames:
            raise InvalidResponse("Cboe CSV missing DATE column", self.key)
        for r in reader:
            try:
                d = datetime.strptime(r["DATE"], "%m/%d/%Y").date()
            except (ValueError, KeyError):
                continue
            if d < start_d:
                continue
            c = _f(r.get("CLOSE") or r.get(symbol))
            bars.append({"date": d, "open": _f(r.get("OPEN")), "high": _f(r.get("HIGH")), "low": _f(r.get("LOW")),
                         "close": c, "adj_close": c, "volume": None})
        return _clean(bars)

    def health_check(self) -> str:
        return f"OK - {len(self.fetch_daily('VIX', date.today().replace(day=1).isoformat()))} recent VIX bars"


class DatahubOilProvider:
    """EIA spot prices (public domain) mirrored by the datahub 'oil-prices' package (ODC-PDDL)."""
    key = "datahub_oil"
    name = "EIA crude oil spot prices (datahub mirror)"
    BASE = "https://raw.githubusercontent.com/datasets/oil-prices/main/data/{}.csv"

    def __init__(self, client: HttpClient):
        self.client = client

    def fetch_daily(self, symbol: str, start: str, end: str | None = None) -> list[dict]:
        if symbol not in ("wti-daily", "brent-daily"):
            raise InvalidResponse(f"Unknown oil series {symbol}", self.key)
        text, _ = self.client.request(self.BASE.format(symbol), provider=self.key, cache_ttl=6 * 3600)
        start_d = date.fromisoformat(start)
        bars = []
        for r in csv.DictReader(io.StringIO(text)):
            try:
                d = date.fromisoformat(r["Date"])
            except (KeyError, ValueError):
                continue
            c = _f(r.get("Price"))
            if d >= start_d:
                bars.append({"date": d, "open": None, "high": None, "low": None, "close": c, "adj_close": c, "volume": None})
        return _clean(bars)

    def health_check(self) -> str:
        return f"OK - {len(self.fetch_daily('wti-daily', date.today().replace(day=1).isoformat()))} recent WTI observations"


class FredProvider:
    """FRED: official JSON API when FRED_API_KEY is set; otherwise the public CSV download (best effort)."""
    key = "fred"
    name = "Federal Reserve Economic Data (FRED)"

    def __init__(self, client: HttpClient, api_key: str = ""):
        self.client, self.api_key = client, api_key

    def fetch_series(self, series_id: str, start: str) -> list[tuple[date, float]]:
        out = []
        if self.api_key:
            data, _ = self.client.request("https://api.stlouisfed.org/fred/series/observations",
                                          params={"series_id": series_id, "api_key": self.api_key, "file_type": "json",
                                                  "observation_start": start}, expect="json", provider=self.key, cache_ttl=3600)
            for o in data.get("observations", []):
                v = _f(o.get("value"))
                if v is not None:
                    out.append((date.fromisoformat(o["date"]), v))
        else:
            text, _ = self.client.request("https://fred.stlouisfed.org/graph/fredgraph.csv",
                                          params={"id": series_id, "cosd": start}, provider=self.key, cache_ttl=3600, timeout=12,
                                          retries=0)
            rows = list(csv.reader(io.StringIO(text)))
            if not rows or len(rows[0]) < 2:
                raise InvalidResponse("FRED CSV has an unexpected layout", self.key)
            for r in rows[1:]:
                if len(r) >= 2:
                    v = _f(r[1])
                    try:
                        d = date.fromisoformat(r[0])
                    except ValueError:
                        continue
                    if v is not None:
                        out.append((d, v))
        if not out:
            raise InvalidResponse(f"FRED returned no observations for {series_id}", self.key)
        return out

    def fetch_daily(self, symbol: str, start: str, end: str | None = None) -> list[dict]:
        return _clean([{"date": d, "open": None, "high": None, "low": None, "close": v, "adj_close": v, "volume": None}
                       for d, v in self.fetch_series(symbol, start)])

    def health_check(self) -> str:
        obs = self.fetch_series("DGS10", date.today().replace(day=1).isoformat())
        return f"OK - {len(obs)} recent DGS10 observations" + ("" if self.api_key else " (keyless CSV endpoint)")


def build_market_providers(client: HttpClient, cfg: dict) -> dict:
    return {
        "eodhd": EODHDProvider(client, cfg.get("EODHD_API_KEY", ""), cfg.get("EODHD_USE_DEMO_TOKEN", True)),
        "tiingo": TiingoProvider(client, cfg.get("TIINGO_API_KEY", "")),
        "alphavantage": AlphaVantageProvider(client, cfg.get("ALPHAVANTAGE_API_KEY", "")),
        "cboe": CboeProvider(client),
        "datahub_oil": DatahubOilProvider(client),
        "fred": FredProvider(client, cfg.get("FRED_API_KEY", "")),
    }


__all__ = ["ProviderError", "build_market_providers", "EODHDProvider", "TiingoProvider", "AlphaVantageProvider",
           "CboeProvider", "DatahubOilProvider", "FredProvider"]
