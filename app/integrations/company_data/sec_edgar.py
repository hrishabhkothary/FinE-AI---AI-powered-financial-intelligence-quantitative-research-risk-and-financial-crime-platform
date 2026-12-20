"""SEC EDGAR adapter: ticker->CIK map, company profile (submissions) and XBRL company facts.

SEC fair-access policy: declare a descriptive User-Agent (set SEC_USER_AGENT to
'Your Name your.email@example.com') and stay well below 10 requests/second
(this client throttles to <= ~6/s).  Only facts carrying an XBRL 'frame'
(SEC's de-duplicated value for a calendar period) are kept.
"""
from __future__ import annotations

from datetime import date

from ..base import HttpClient, InvalidResponse

CONCEPTS = {  # canonical name -> candidate us-gaap tags (first one present wins)
    "Revenue": ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet"],
    "NetIncome": ["NetIncomeLoss"],
    "OperatingIncome": ["OperatingIncomeLoss"],
    "TotalAssets": ["Assets"],
    "TotalLiabilities": ["Liabilities"],
    "StockholdersEquity": ["StockholdersEquity"],
    "CashAndEquivalents": ["CashAndCashEquivalentsAtCarryingValue"],
    "OperatingCashFlow": ["NetCashProvidedByUsedInOperatingActivities"],
    "LongTermDebt": ["LongTermDebtNoncurrent", "LongTermDebt"],
    "EPSDiluted": ["EarningsPerShareDiluted"],
}


class SecEdgarProvider:
    key = "sec_edgar"

    def __init__(self, client: HttpClient, user_agent: str):
        self.client = client
        self.headers = {"User-Agent": user_agent, "Accept-Encoding": "gzip, deflate"}

    def ticker_map(self) -> dict:
        data, _ = self.client.request("https://www.sec.gov/files/company_tickers.json", headers=self.headers,
                                      expect="json", provider=self.key, cache_ttl=24 * 3600)
        return {v["ticker"].upper(): str(v["cik_str"]).zfill(10) for v in data.values()}

    def profile(self, cik: str) -> dict:
        d, _ = self.client.request(f"https://data.sec.gov/submissions/CIK{cik}.json", headers=self.headers,
                                   expect="json", provider=self.key, cache_ttl=24 * 3600)
        return {"cik": cik, "name": d.get("name"), "sic": d.get("sic"), "sic_description": d.get("sicDescription"),
                "tickers": d.get("tickers") or [], "exchanges": ",".join(e for e in (d.get("exchanges") or []) if e),
                "fiscal_year_end": d.get("fiscalYearEnd"), "state_of_incorporation": d.get("stateOfIncorporation")}

    def facts(self, cik: str) -> list[dict]:
        d, _ = self.client.request(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json", headers=self.headers,
                                   expect="json", provider=self.key, cache_ttl=12 * 3600)
        gaap = (d.get("facts") or {}).get("us-gaap")
        if not isinstance(gaap, dict):
            raise InvalidResponse(f"No us-gaap facts for CIK {cik}", self.key)
        out = []
        for canonical, tags in CONCEPTS.items():
            tag = next((t for t in tags if t in gaap), None)
            if not tag:
                continue
            node = gaap[tag]
            for unit, items in (node.get("units") or {}).items():
                for it in items:
                    frame = it.get("frame")
                    if not frame or it.get("val") is None:
                        continue
                    try:
                        end = date.fromisoformat(it["end"])
                        start = date.fromisoformat(it["start"]) if it.get("start") else None
                        filed = date.fromisoformat(it["filed"]) if it.get("filed") else None
                    except (KeyError, ValueError):
                        continue
                    out.append({"concept": canonical, "label": node.get("label") or tag, "unit": unit,
                                "value": float(it["val"]), "period_start": start, "period_end": end,
                                "fiscal_year": it.get("fy"), "fiscal_period": it.get("fp"), "form": it.get("form"),
                                "filed": filed, "accession": it.get("accn"), "frame": frame})
        return out

    def health_check(self) -> str:
        m = self.ticker_map()
        return f"OK - ticker map with {len(m):,} entries"
