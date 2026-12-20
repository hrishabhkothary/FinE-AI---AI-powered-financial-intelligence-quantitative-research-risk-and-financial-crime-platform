"""REAL provider checks (network). Skipped unless pytest is run with --live.

These verify that the documented keyless sources still respond in the expected format.
"""
from datetime import date, timedelta

import pytest

from app.integrations.base import HttpClient, ProviderUnavailable
from app.integrations.company_data.sec_edgar import SecEdgarProvider
from app.integrations.economic_data.providers import FedH10Provider, TreasuryYieldProvider, WorldBankProvider
from app.integrations.market_data.providers import CboeProvider, DatahubOilProvider, EODHDProvider, FredProvider
from app.integrations.sanctions.ofac import OfacSdnProvider

pytestmark = pytest.mark.live
RECENT = (date.today() - timedelta(days=40)).isoformat()


@pytest.fixture(scope="module")
def http():
    return HttpClient(timeout=30, max_retries=1)


def test_eodhd_demo_token(http):
    bars = EODHDProvider(http).fetch_daily("AAPL.US", RECENT)
    assert len(bars) >= 10 and bars[-1]["adj_close"] > 0


def test_cboe_vix(http):
    assert len(CboeProvider(http).fetch_daily("VIX", RECENT)) >= 10


def test_eia_oil_mirror(http):
    assert len(DatahubOilProvider(http).fetch_daily("wti-daily", (date.today() - timedelta(days=90)).isoformat())) >= 10


def test_treasury_h10_worldbank(http):
    assert TreasuryYieldProvider(http).fetch(RECENT)["UST_10Y"]
    assert FedH10Provider(http).fetch(RECENT)["FX_EURUSD"]
    assert WorldBankProvider(http).fetch("2015-01-01")["US_GDP_GROWTH"]


def test_sec_edgar_ticker_map(http):
    assert SecEdgarProvider(http, "FinE-AI/1.0 (local research demo)").ticker_map()["AAPL"] == "0000320193"


def test_ofac_sdn_list(http):
    data = OfacSdnProvider(http).fetch()
    assert len(data["entries"]) > 5000


def test_fred_keyless_best_effort(http):
    try:
        assert FredProvider(http).fetch_series("DGS10", RECENT)
    except ProviderUnavailable as exc:
        pytest.xfail(f"keyless FRED CSV endpoint unavailable/throttled: {exc.message} (set FRED_API_KEY)")
