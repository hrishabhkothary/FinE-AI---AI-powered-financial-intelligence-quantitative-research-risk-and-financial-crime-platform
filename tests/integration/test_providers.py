"""Integration tests for data adapters using MOCKED HTTP (no network). Real-provider checks live in test_live.py."""
import json
from datetime import date

import pytest

from app.integrations import base
from app.integrations.company_data.sec_edgar import SecEdgarProvider
from app.integrations.economic_data.providers import BLSProvider, FedH10Provider, TreasuryYieldProvider, WorldBankProvider
from app.integrations.market_data.providers import (AlphaVantageProvider, CboeProvider, DatahubOilProvider, EODHDProvider,
                                                    FredProvider, TiingoProvider)
from app.integrations.sanctions.ofac import OfacSdnProvider
from tests.conftest import ConnErr, FakeResponse, TimeoutErr


# ------------------------------------------------------------------ HttpClient resilience
def test_retries_then_succeeds_on_server_error(fake_http):
    c = fake_http([FakeResponse(503, "busy"), ConnErr("reset"), FakeResponse(200, {"ok": 1})])
    data, meta = c.request("https://example.org/x", expect="json")
    assert data == {"ok": 1} and len(c.session.calls) == 3


def test_rate_limit_and_timeout_surface_typed_errors(fake_http):
    with pytest.raises(base.RateLimited):
        fake_http([FakeResponse(429, "slow down", {"Retry-After": "1"})] * 3).request("https://example.org/x")
    with pytest.raises(base.ProviderUnavailable, match="Timed out"):
        fake_http([TimeoutErr()] * 3).request("https://example.org/x")


@pytest.mark.parametrize("status,exc", [(401, base.MissingCredentials), (403, base.NotEntitled), (404, base.InvalidResponse)])
def test_client_errors_are_not_retried(fake_http, status, exc):
    c = fake_http([FakeResponse(status, "no")])
    with pytest.raises(exc):
        c.request("https://example.org/x")
    assert len(c.session.calls) == 1


def test_malformed_json_and_url_redaction(fake_http):
    with pytest.raises(base.InvalidResponse):
        fake_http([FakeResponse(200, "<html>not json")]).request("https://example.org/x", expect="json")
    assert base.redact_url("https://a.io/q?symbol=X&api_token=SECRET&apikey=K2") == "https://a.io/q?symbol=X&api_token=***&apikey=***"


def test_disk_cache_serves_repeat_requests(tmp_path):
    from tests.conftest import FakeSession

    c = base.HttpClient(session=FakeSession([FakeResponse(200, {"v": 1})]), cache_dir=str(tmp_path), sleep=lambda s: None)
    first, m1 = c.request("https://example.org/c", expect="json", cache_ttl=60)
    second, m2 = c.request("https://example.org/c", expect="json", cache_ttl=60)
    assert first == second == {"v": 1} and m2["cached"] is True and len(c.session.calls) == 1


# ------------------------------------------------------------------ market data adapters
EOD = [{"date": "2026-12-16", "open": 10, "high": 11, "low": 9, "close": 10.5, "adjusted_close": 5.25, "volume": 100},
       {"date": "2026-12-17", "open": 10.5, "high": 12, "low": 10, "close": 11.0, "adjusted_close": 5.5, "volume": 120},
       {"date": "bad-date", "close": 1}]


def test_eodhd_parsing_and_demo_token_gating(fake_http):
    p = EODHDProvider(fake_http([FakeResponse(200, EOD)]), api_key="", allow_demo=True)
    bars = p.fetch_daily("AAPL.US", "2026-12-01")
    assert len(bars) == 2 and bars[1]["adj_close"] == 5.5 and bars[0]["date"] == date(2026, 12, 16)
    with pytest.raises(base.MissingCredentials, match="EODHD_API_KEY"):
        p.fetch_daily("MSFT.US", "2026-12-01")
    assert EODHDProvider(None, api_key="k").token_for("MSFT.US") == ("k", False)


def test_tiingo_and_alphavantage_error_handling(fake_http):
    with pytest.raises(base.MissingCredentials):
        TiingoProvider(fake_http([]), "").fetch_daily("SPY", "2026-01-01")
    t = TiingoProvider(fake_http([FakeResponse(200, [{"date": "2026-12-17T00:00:00.000Z", "open": 1, "high": 2, "low": 0.5, "close": 1.5,
                                                      "adjClose": 1.4, "volume": 9}])]), "key")
    assert t.fetch_daily("SPY", "2026-01-01")[0]["adj_close"] == 1.4
    with pytest.raises(base.RateLimited):
        AlphaVantageProvider(fake_http([FakeResponse(200, {"Note": "Thank you for using Alpha Vantage"})]), "k").fetch_daily("IBM", "2026-01-01")
    with pytest.raises(base.NotEntitled):
        AlphaVantageProvider(fake_http([FakeResponse(200, {"Information": "demo key"})]), "k").fetch_daily("IBM", "2026-01-01")
    av = AlphaVantageProvider(fake_http([FakeResponse(200, {"Time Series (Daily)": {"2026-12-17": {"1. open": "1", "2. high": "2", "3. low": "0.5",
                                                                                                  "4. close": "1.5", "5. volume": "10"}}})]), "k")
    assert av.fetch_daily("IBM", "2026-01-01")[0]["close"] == 1.5


def test_cboe_oil_and_fred_csv_parsers(fake_http):
    cboe = CboeProvider(fake_http([FakeResponse(200, "DATE,OPEN,HIGH,LOW,CLOSE\n12/16/2026,20,21,19,20.5\n12/17/2026,20.5,22,20,21\n")]))
    assert [b["close"] for b in cboe.fetch_daily("VIX", "2026-12-01")] == [20.5, 21.0]
    oil = DatahubOilProvider(fake_http([FakeResponse(200, "Date,Price\n2026-12-14,79.19\n2026-12-15,77.73\n")]))
    assert oil.fetch_daily("wti-daily", "2026-12-15")[0]["close"] == 77.73
    fred = FredProvider(fake_http([FakeResponse(200, "observation_date,SP500\n2026-12-15,6800.1\n2026-12-16,\n2026-12-17,6810.5\n")]))
    assert [v for _, v in fred.fetch_series("SP500", "2026-12-01")] == [6800.1, 6810.5]
    keyed = FredProvider(fake_http([FakeResponse(200, {"observations": [{"date": "2026-12-17", "value": "4.1"}, {"date": "2026-12-18", "value": "."}]})]), "key")
    assert keyed.fetch_series("DGS10", "2026-12-01") == [(date(2026, 12, 17), 4.1)]


# ------------------------------------------------------------------ macro adapters
def test_treasury_h10_bls_worldbank_parsers(fake_http):
    tr = TreasuryYieldProvider(fake_http([FakeResponse(200, 'Date,"3 Mo","2 Yr","10 Yr","30 Yr"\n12/17/2026,4.40,4.81,4.99,5.38\n')]))
    assert tr.fetch("2026-01-01")["UST_10Y"] == [(date(2026, 12, 17), 4.99)]
    h10 = ('"Series Description","Euro-Area Euro","Japanese Yen"\n"Unit:","Number","Number"\n'
           '"Time Period","RXI$US_N.B.EU","RXI_N.B.JA"\n2026-12-01,1.0862,ND\n2026-12-02,1.0835,160.95\n')
    out = FedH10Provider(fake_http([FakeResponse(200, h10)])).fetch("2026-12-01")
    assert out["FX_EURUSD"][1] == (date(2026, 12, 2), 1.0835) and out["FX_USDJPY"] == [(date(2026, 12, 2), 160.95)]
    bls = {"status": "REQUEST_SUCCEEDED", "Results": {"series": [{"seriesID": "LNS14000000", "data": [
        {"year": "2026", "period": "M11", "value": "4.0"}, {"year": "2025", "period": "M13", "value": "4.1"}]}]}}
    assert BLSProvider(fake_http([FakeResponse(200, bls)])).fetch("2025-01-01")["US_UNEMPLOYMENT"] == [(date(2026, 11, 1), 4.0)]
    with pytest.raises(base.ProviderError):
        BLSProvider(fake_http([FakeResponse(200, {"status": "REQUEST_NOT_PROCESSED", "message": ["daily threshold"]})])).fetch("2025-01-01")
    wb = [{"page": 1}, [{"date": "2025", "value": 2.16}, {"date": "2024", "value": None}]]
    assert WorldBankProvider(fake_http([FakeResponse(200, wb)])).fetch("2015-01-01")["US_GDP_GROWTH"] == [(date(2025, 12, 31), 2.16)]


def test_sec_facts_keep_only_framed_values(fake_http):
    facts = {"facts": {"us-gaap": {"NetIncomeLoss": {"label": "Net income", "units": {"USD": [
        {"start": "2025-01-01", "end": "2025-12-31", "val": 10.0, "fy": 2025, "fp": "FY", "form": "10-K", "filed": "2026-02-01", "accn": "a", "frame": "CY2025"},
        {"start": "2025-01-01", "end": "2025-12-31", "val": 10.0, "fy": 2026, "fp": "FY", "form": "10-K", "filed": "2027-02-01", "accn": "b"}]}}}}}
    out = SecEdgarProvider(fake_http([FakeResponse(200, facts)]), "ua").facts("0000000001")
    assert len(out) == 1 and out[0]["concept"] == "NetIncome" and out[0]["frame"] == "CY2025"


def test_ofac_parser_handles_nulls_and_aliases(fake_http):
    sdn = "".join(f'{i},"ENTITY {i}",-0- ,"IRAN",-0- ,-0- ,-0- ,-0- ,-0- ,-0- ,-0- ,"remark"\r\n' for i in range(1, 1201)) + "\x1a"
    alt = '5,1,"aka","ALIAS FIVE",-0- \r\n'
    data = OfacSdnProvider(fake_http([FakeResponse(200, sdn), FakeResponse(200, alt)])).fetch()
    assert len(data["entries"]) == 1200 and data["entries"][4]["aliases"] == ["ALIAS FIVE"]
    assert data["entries"][0]["entry_type"] == "entity" and data["entries"][0]["programs"] == "IRAN"
    with pytest.raises(base.InvalidResponse):
        OfacSdnProvider(fake_http([FakeResponse(200, '1,"X",-0- ,"P"\r\n'), FakeResponse(200, "")])).fetch()
