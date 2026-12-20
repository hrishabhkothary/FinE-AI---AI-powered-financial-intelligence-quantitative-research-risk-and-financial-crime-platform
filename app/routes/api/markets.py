"""Market, macro, company, quant research and dashboard endpoints."""
from __future__ import annotations

from datetime import date, timedelta

from flask import request
from flask_login import current_user

from ...engines.portfolio import analytics as pa
from ...engines.quantitative.indicators import INDICATOR_CATALOG
from ...security.guards import api_permission, rate_limit
from ...services import dashboard_service, market_service as ms
from ...utilities.http import ApiError, body_json, ok, v_date, v_num, v_symbol, v_symbols
from . import api_bp


@api_bp.get("/dashboard")
@api_permission("market:read")
def dashboard():
    """Executive overview payload (markets, portfolio, risk, models, financial crime, data freshness)."""
    pid = request.args.get("portfolio_id", type=int)
    return ok(dashboard_service.executive_summary(current_user, pid))


@api_bp.get("/market/assets")
@api_permission("market:read")
def assets():
    """All instruments with latest price, changes, volatility, source and as-of date."""
    return ok(ms.list_assets(investable_only=request.args.get("investable") == "1"))


@api_bp.get("/market/assets/<symbol>/history")
@api_permission("market:read")
def asset_history(symbol):
    """Daily OHLCV history (split/dividend-adjusted by default)."""
    args = request.args
    start = v_date(args, "start") or (date.today() - timedelta(days=int(args.get("days", 730))))
    h = ms.history(v_symbol(symbol), start, v_date(args, "end"), adjusted=args.get("adjusted", "1") != "0")
    return ok(h)


@api_bp.get("/market/indicator-catalog")
@api_permission("market:read")
def indicator_catalog():
    """Supported technical indicators and default parameters."""
    return ok(INDICATOR_CATALOG)


@api_bp.post("/market/indicators")
@api_permission("market:read")
@rate_limit("indicators", 60)
def indicators():
    """Compute indicators for a symbol: {symbol, indicators:[{name, ...params}], start, end}."""
    b = body_json()
    specs = b.get("indicators") or [{"name": "sma", "window": 50}, {"name": "sma", "window": 200}]
    if not isinstance(specs, list) or len(specs) > 12:
        raise ApiError("indicators must be a list of at most 12 specs.", 422, "validation_error")
    start = v_date(b, "start") or (date.today() - timedelta(days=730))
    return ok(ms.indicators(v_symbol(b.get("symbol")), specs, start, v_date(b, "end")))


@api_bp.get("/market/signals")
@api_permission("market:read")
def signals():
    """Technical signal scan across instruments (RSI, crosses, bands, volatility spikes)."""
    return ok(ms.signal_scan())


@api_bp.get("/market/factors")
@api_permission("market:read")
def factors():
    """Cross-sectional factor snapshot (momentum, volatility, trend)."""
    return ok(ms.factor_snapshot())


@api_bp.get("/market/volatility")
@api_permission("market:read")
def unusual_vol():
    """Instruments with unusually high 20-day volatility versus their past year."""
    return ok(ms.unusual_volatility(float(request.args.get("threshold", 1.5))))


@api_bp.get("/market/correlation")
@api_permission("market:read")
def correlation():
    """Correlation matrix of daily returns: ?symbols=AAPL,VTI&lookback=252."""
    syms = v_symbols({"symbols": request.args.get("symbols", "")}, "symbols", 2, 20)
    lookback = int(v_num(request.args, "lookback", default=252, lo=30, hi=2000, integer=True))
    dates, closes, _ = ms.calendar_closes(syms, date.today() - timedelta(days=int(lookback * 1.6) + 30))
    rdates, rets = pa.aligned_returns(dates, closes, lookback)
    out = pa.correlation_table(rets)
    out.update({"observations": len(rdates), "period": [rdates[0], rdates[-1]] if rdates else None})
    return ok(out)


@api_bp.get("/macro/series")
@api_permission("market:read")
def macro_series():
    """Macro-economic series with latest value, date and source."""
    return ok(ms.macro_series_list())


@api_bp.get("/macro/series/<code>")
@api_permission("market:read")
def macro_history(code):
    """History of one macro series."""
    return ok(ms.macro_history(code.upper()[:60], v_date(request.args, "start")))


@api_bp.get("/macro/highlights")
@api_permission("market:read")
def macro_highlights():
    """Key macro indicators (yields, spread, CPI YoY, unemployment, FX, GDP growth)."""
    return ok(ms.macro_highlights())


@api_bp.get("/companies")
@api_permission("market:read")
def companies():
    """Companies with SEC EDGAR fundamentals stored."""
    return ok(ms.company_list())


@api_bp.get("/companies/<ticker>/fundamentals")
@api_permission("market:read")
def fundamentals(ticker):
    """SEC XBRL fundamentals and derived ratios for a ticker."""
    return ok(ms.fundamentals(v_symbol(ticker, "ticker")))
