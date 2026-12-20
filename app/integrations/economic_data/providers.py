"""Official macro-economic data adapters (all keyless, public-domain or open licences).

* U.S. Treasury daily par yield curve (public domain)
* Federal Reserve H.10 foreign exchange rates (public domain)
* U.S. Bureau of Labor Statistics API v1 (public domain; keyless tier: limited daily queries)
* World Bank Indicators API (CC BY 4.0)
Each adapter returns ``{series_code: [(date, value), ...]}``.
"""
from __future__ import annotations

import csv
import io
from datetime import date, datetime

from ..base import HttpClient, InvalidResponse, ProviderError


def _f(x):
    try:
        return float(x) if x not in (None, "", ".", "ND", "NA") else None
    except (TypeError, ValueError):
        return None


TREASURY_TENORS = {"3 Mo": "UST_3M", "2 Yr": "UST_2Y", "10 Yr": "UST_10Y", "30 Yr": "UST_30Y"}
H10_SERIES = {"RXI$US_N.B.EU": "FX_EURUSD", "RXI$US_N.B.UK": "FX_GBPUSD", "RXI_N.B.JA": "FX_USDJPY",
              "RXI_N.B.CH": "FX_USDCNY", "RXI_N.B.CA": "FX_USDCAD", "RXI_N.B.IN": "FX_USDINR"}
BLS_SERIES = {"CUUR0000SA0": "US_CPI_U", "LNS14000000": "US_UNEMPLOYMENT", "CES0000000001": "US_NONFARM_PAYROLLS"}


class TreasuryYieldProvider:
    key = "us_treasury"
    URL = ("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/all/all"
           "?type=daily_treasury_yield_curve&field_tdr_date_value=all&page&_format=csv")

    def __init__(self, client: HttpClient):
        self.client = client

    def fetch(self, start: str) -> dict:
        text, _ = self.client.request(self.URL, provider=self.key, cache_ttl=6 * 3600)
        reader = csv.DictReader(io.StringIO(text))
        if not reader.fieldnames or "Date" not in reader.fieldnames:
            raise InvalidResponse("Treasury CSV missing Date column", self.key)
        start_d = date.fromisoformat(start)
        out = {code: [] for code in TREASURY_TENORS.values()}
        for r in reader:
            try:
                d = datetime.strptime(r["Date"], "%m/%d/%Y").date()
            except (ValueError, KeyError):
                continue
            if d < start_d:
                continue
            for col, code in TREASURY_TENORS.items():
                v = _f(r.get(col))
                if v is not None:
                    out[code].append((d, v))
        for code in out:
            out[code].sort()
        if not any(out.values()):
            raise InvalidResponse("Treasury CSV contained no observations", self.key)
        return out

    def health_check(self) -> str:
        data = self.fetch(date.today().replace(day=1).isoformat())
        return f"OK - {len(data['UST_10Y'])} recent 10Y yield observations"


class FedH10Provider:
    key = "fed_h10"
    URL = "https://www.federalreserve.gov/datadownload/Output.aspx"
    PACKAGE = "60f32914ab61dfab590e0e470153e3ae"  # H.10 daily rates package

    def __init__(self, client: HttpClient):
        self.client = client

    def fetch(self, start: str) -> dict:
        s = date.fromisoformat(start)
        url = (f"{self.URL}?rel=H10&series={self.PACKAGE}&from={s.strftime('%m/%d/%Y')}"
               f"&to={date.today().strftime('%m/%d/%Y')}&filetype=csv&label=include&layout=seriescolumn")
        header, rows = None, []
        for attempt in range(3):  # the endpoint intermittently answers HTTP 200 with an empty/HTML body
            text, _ = self.client.request(url, provider=self.key, cache_ttl=0 if attempt else 6 * 3600)
            rows = list(csv.reader(io.StringIO(text)))
            header = next((r for r in rows if r and r[0].strip().lstrip("\ufeff") == "Time Period"), None)
            if header:
                break
            self.client.sleep(2 * (attempt + 1))
        if not header:
            raise InvalidResponse("H.10 response was not the expected CSV (missing 'Time Period' row) after 3 attempts", self.key)
        cols = {i: H10_SERIES[c] for i, c in enumerate(header) if c in H10_SERIES}
        out = {code: [] for code in H10_SERIES.values()}
        for r in rows[rows.index(header) + 1:]:
            if not r:
                continue
            try:
                d = date.fromisoformat(r[0])
            except ValueError:
                continue
            for i, code in cols.items():
                v = _f(r[i]) if i < len(r) else None
                if v is not None:
                    out[code].append((d, v))
        if not any(out.values()):
            raise InvalidResponse("H.10 CSV contained no observations", self.key)
        return out

    def health_check(self) -> str:
        data = self.fetch(date.today().replace(day=1).isoformat())
        return f"OK - {len(data['FX_EURUSD'])} recent EUR/USD observations"


class BLSProvider:
    key = "bls"
    URL = "https://api.bls.gov/publicAPI/v1/timeseries/data/"

    def __init__(self, client: HttpClient):
        self.client = client

    def fetch(self, start: str) -> dict:
        start_year = max(int(start[:4]), date.today().year - 9)  # keyless v1 serves at most 10 years
        body = {"seriesid": list(BLS_SERIES), "startyear": str(start_year), "endyear": str(date.today().year)}
        data, _ = self.client.request(self.URL, method="POST", json_body=body, headers={"Content-Type": "application/json"},
                                      expect="json", provider=self.key, cache_ttl=12 * 3600)
        if data.get("status") != "REQUEST_SUCCEEDED":
            raise ProviderError(f"BLS API: {data.get('status')} {data.get('message')}", self.key)
        out = {}
        for s in data.get("Results", {}).get("series", []):
            code = BLS_SERIES.get(s.get("seriesID"))
            if not code:
                continue
            obs = []
            for o in s.get("data", []):
                p = o.get("period", "")
                if not p.startswith("M") or p == "M13":
                    continue
                v = _f(str(o.get("value", "")).replace(",", ""))
                if v is not None:
                    obs.append((date(int(o["year"]), int(p[1:]), 1), v))
            out[code] = sorted(obs)
        if not out:
            raise InvalidResponse("BLS returned no series", self.key)
        return out

    def health_check(self) -> str:
        data = self.fetch(f"{date.today().year - 1}-01-01")
        return f"OK - {sum(len(v) for v in data.values())} observations across {len(data)} series"


class WorldBankProvider:
    key = "world_bank"

    def __init__(self, client: HttpClient):
        self.client = client

    def fetch(self, start: str) -> dict:
        data, _ = self.client.request("https://api.worldbank.org/v2/country/USA/indicator/NY.GDP.MKTP.KD.ZG",
                                      params={"format": "json", "per_page": 100, "date": f"{start[:4]}:{date.today().year}"},
                                      expect="json", provider=self.key, cache_ttl=24 * 3600)
        if not isinstance(data, list) or len(data) < 2 or not isinstance(data[1], list):
            raise InvalidResponse("World Bank response has an unexpected layout", self.key)
        obs = [(date(int(o["date"]), 12, 31), float(o["value"])) for o in data[1] if o.get("value") is not None]
        return {"US_GDP_GROWTH": sorted(obs)}

    def health_check(self) -> str:
        data = self.fetch("2015-01-01")
        return f"OK - {len(data['US_GDP_GROWTH'])} annual GDP growth observations"


MACRO_SERIES_META = {
    "UST_3M": ("U.S. Treasury 3-month par yield", "percent", "daily", "rates", "us_treasury"),
    "UST_2Y": ("U.S. Treasury 2-year par yield", "percent", "daily", "rates", "us_treasury"),
    "UST_10Y": ("U.S. Treasury 10-year par yield", "percent", "daily", "rates", "us_treasury"),
    "UST_30Y": ("U.S. Treasury 30-year par yield", "percent", "daily", "rates", "us_treasury"),
    "FX_EURUSD": ("U.S. dollars per euro (H.10 noon buying rate)", "USD per EUR", "daily", "fx", "fed_h10"),
    "FX_GBPUSD": ("U.S. dollars per British pound (H.10)", "USD per GBP", "daily", "fx", "fed_h10"),
    "FX_USDJPY": ("Japanese yen per U.S. dollar (H.10)", "JPY per USD", "daily", "fx", "fed_h10"),
    "FX_USDCNY": ("Chinese yuan per U.S. dollar (H.10)", "CNY per USD", "daily", "fx", "fed_h10"),
    "FX_USDCAD": ("Canadian dollars per U.S. dollar (H.10)", "CAD per USD", "daily", "fx", "fed_h10"),
    "FX_USDINR": ("Indian rupees per U.S. dollar (H.10)", "INR per USD", "daily", "fx", "fed_h10"),
    "US_CPI_U": ("CPI-U, all items, U.S. city average (NSA, 1982-84=100)", "index", "monthly", "inflation", "bls"),
    "US_UNEMPLOYMENT": ("Unemployment rate, 16 years and over (SA)", "percent", "monthly", "labour", "bls"),
    "US_NONFARM_PAYROLLS": ("All employees, total nonfarm (SA)", "thousands", "monthly", "labour", "bls"),
    "US_GDP_GROWTH": ("U.S. real GDP growth (annual %)", "percent", "annual", "growth", "world_bank"),
}


def build_macro_providers(client: HttpClient) -> dict:
    return {"us_treasury": TreasuryYieldProvider(client), "fed_h10": FedH10Provider(client),
            "bls": BLSProvider(client), "world_bank": WorldBankProvider(client)}
