"""Market, macro and company data read-services (single source of truth for every module)."""
from __future__ import annotations

import math
from datetime import date, timedelta

from sqlalchemy import func, select

from ..engines.quantitative import indicators as ind
from ..engines.quantitative.mathx import mean, pct_change, round_or_none, stdev
from ..extensions import db
from ..models import Asset, Company, CompanyFact, DataSource, MacroObservation, MacroSeries, PriceBar
from ..utilities.http import ApiError

STALE_DAYS = 5


def get_asset(symbol: str) -> Asset:
    a = db.session.execute(select(Asset).where(Asset.symbol == symbol.upper())).scalar_one_or_none()
    if a is None:
        raise ApiError(f"Unknown symbol '{symbol}'.", 404, "unknown_symbol")
    return a


def _source_meta(a: Asset) -> dict:
    s = a.source
    return {"source": s.name if s else None, "source_key": s.key if s else None,
            "provider": s.provider if s else None, "data_nature": s.data_nature if s else None,
            "timeliness": s.timeliness if s else None, "retrieved_at": s.last_success_at if s else None}


def history(symbol: str, start: date | None = None, end: date | None = None, adjusted: bool = True) -> dict:
    """Price history; with ``adjusted`` the OHLC are rescaled by adj_close/close (split/dividend adjusted)."""
    a = get_asset(symbol)
    q = select(PriceBar.date, PriceBar.open, PriceBar.high, PriceBar.low, PriceBar.close, PriceBar.adj_close,
               PriceBar.volume).where(PriceBar.asset_id == a.id)
    if start:
        q = q.where(PriceBar.date >= start)
    if end:
        q = q.where(PriceBar.date <= end)
    rows = db.session.execute(q.order_by(PriceBar.date)).all()
    out = {"dates": [], "open": [], "high": [], "low": [], "close": [], "volume": []}
    for r in rows:
        f = (r.adj_close / r.close) if adjusted and r.adj_close and r.close else 1.0
        out["dates"].append(r.date)
        out["close"].append(r.close * f)
        out["open"].append(r.open * f if r.open is not None else None)
        out["high"].append(r.high * f if r.high is not None else None)
        out["low"].append(r.low * f if r.low is not None else None)
        out["volume"].append(r.volume)
    has_ohlc = bool(rows) and a.price_type == "ohlcv" and all(
        x is not None for x in out["open"] + out["high"] + out["low"])
    has_volume = bool(rows) and all(v is not None for v in out["volume"]) and any(out["volume"])
    out.update({"symbol": a.symbol, "name": a.name, "asset_class": a.asset_class, "sector": a.sector,
                "currency": a.currency, "has_ohlc": has_ohlc, "has_volume": has_volume, "adjusted": adjusted,
                "as_of": out["dates"][-1] if rows else None, "observations": len(rows), **_source_meta(a)})
    return out


def asset_summary(a: Asset) -> dict:
    rows = db.session.execute(select(PriceBar.date, PriceBar.close, PriceBar.adj_close).where(PriceBar.asset_id == a.id)
                              .order_by(PriceBar.date.desc()).limit(300)).all()[::-1]
    base = {"symbol": a.symbol, "name": a.name, "asset_class": a.asset_class, "sector": a.sector, "currency": a.currency,
            "investable": a.investable, "price_type": a.price_type, "provider_symbol": a.provider_symbol, **_source_meta(a)}
    if not rows:
        return {**base, "last": None, "as_of": None, "stale": True, "observations": 0}
    closes = [(r.adj_close or r.close) for r in rows]
    dates = [r.date for r in rows]
    last = closes[-1]

    def back(k):
        return round_or_none(last / closes[-1 - k] - 1.0) if len(closes) > k else None

    ytd_base = next((c for d, c in zip(reversed(dates), reversed(closes)) if d.year < dates[-1].year), None)
    rets = pct_change(closes[-21:]) if len(closes) > 21 else []
    year = closes[-252:]
    return {**base, "last": round_or_none(rows[-1].close, 6), "last_adjusted": round_or_none(last, 6), "as_of": dates[-1],
            "change_1d": back(1), "change_1m": back(21), "change_3m": back(63),
            "change_ytd": round_or_none(last / ytd_base - 1.0) if ytd_base else None,
            "volatility_20d": round_or_none(stdev(rets) * math.sqrt(252)) if len(rets) > 5 else None,
            "high_52w": round_or_none(max(year), 6), "low_52w": round_or_none(min(year), 6),
            "stale": (date.today() - dates[-1]).days > STALE_DAYS,
            "observations": db.session.scalar(select(func.count(PriceBar.id)).where(PriceBar.asset_id == a.id))}


def list_assets(investable_only: bool = False) -> list[dict]:
    q = select(Asset).where(Asset.is_active.is_(True))
    if investable_only:
        q = q.where(Asset.investable.is_(True))
    return [asset_summary(a) for a in db.session.execute(q.order_by(Asset.investable.desc(), Asset.symbol)).scalars()]


def symbols_with_data(investable_only: bool = True, min_obs: int = 60) -> list[str]:
    q = (select(Asset.symbol).join(PriceBar, PriceBar.asset_id == Asset.id).where(Asset.is_active.is_(True))
         .group_by(Asset.id).having(func.count(PriceBar.id) >= min_obs))
    if investable_only:
        q = q.where(Asset.investable.is_(True))
    return list(db.session.execute(q).scalars())


def aligned_bars(symbols: list[str], start: date | None = None, end: date | None = None) -> tuple[list[date], dict, dict]:
    """Intersection calendar of all symbols (used by the backtester) + provenance."""
    hist = {s: history(s, start, end) for s in symbols}
    for s, h in hist.items():
        if not h["dates"]:
            raise ApiError(f"No price data stored for {s}. Refresh market data first.", 409, "no_data")
    common = set(hist[symbols[0]]["dates"])
    for s in symbols[1:]:
        common &= set(hist[s]["dates"])
    dates = sorted(common)
    bars = {}
    for s, h in hist.items():
        pos = {d: i for i, d in enumerate(h["dates"])}
        idx = [pos[d] for d in dates]
        bars[s] = {k: [h[k][i] for i in idx] for k in ("open", "high", "low", "close")}
        bars[s]["has_ohlc"] = h["has_ohlc"]
    prov = {s: {"source": h["source"], "data_nature": h["data_nature"], "as_of": h["as_of"], "adjusted": h["adjusted"],
                "observations": h["observations"]} for s, h in hist.items()}
    return dates, bars, prov


def calendar_closes(symbols: list[str], start: date | None = None, end: date | None = None,
                    calendar_symbol: str | None = None) -> tuple[list[date], dict, dict]:
    """Closes on a reference trading calendar with forward fill (portfolio valuation / risk)."""
    hist = {s: history(s, start, end) for s in symbols}
    cal_sym = calendar_symbol if calendar_symbol in hist and hist[calendar_symbol]["dates"] else None
    if cal_sym is None:
        equity_like = [s for s in symbols if hist[s]["asset_class"] in ("equity", "etf", "equity_index")]
        pool = equity_like or symbols
        dates = sorted(set().union(*[set(hist[s]["dates"]) for s in pool])) if pool else []
    else:
        dates = hist[cal_sym]["dates"]
    closes = {}
    for s, h in hist.items():
        series = dict(zip(h["dates"], h["close"]))
        last, out = None, []
        keys = h["dates"]
        j = 0
        for d in dates:
            while j < len(keys) and keys[j] <= d:
                last = series[keys[j]]
                j += 1
            out.append(last)
        closes[s] = out
    meta = {s: {"as_of": h["as_of"], "source": h["source"], "data_nature": h["data_nature"], "name": h["name"],
                "asset_class": h["asset_class"], "sector": h["sector"], "currency": h["currency"]} for s, h in hist.items()}
    return dates, closes, meta


def indicators(symbol: str, specs: list[dict], start: date | None = None, end: date | None = None) -> dict:
    h = history(symbol, start, end)
    if len(h["close"]) < 30:
        raise ApiError(f"Not enough data for {symbol} ({len(h['close'])} observations).", 409, "insufficient_data")
    c = h["close"]
    out, unavailable = {}, []
    for spec in specs:
        name = spec.get("name")
        p = {k: v for k, v in spec.items() if k != "name"}
        meta = ind.INDICATOR_CATALOG.get(name)
        if meta is None:
            raise ApiError(f"Unknown indicator '{name}'.", 422, "validation_error")
        if meta["needs"] == "ohlc" and not h["has_ohlc"]:
            unavailable.append({"indicator": name, "reason": "requires genuine high/low data; this series is close-only"})
            continue
        if meta["needs"] == "volume" and not h["has_volume"]:
            unavailable.append({"indicator": name, "reason": "requires volume data, which this provider does not supply"})
            continue
        try:
            if name == "sma":
                out[f"sma_{int(p.get('window', 20))}"] = ind.sma(c, int(p.get("window", 20)))
            elif name == "ema":
                out[f"ema_{int(p.get('span', 20))}"] = ind.ema(c, int(p.get("span", 20)))
            elif name == "rsi":
                out["rsi"] = ind.rsi(c, int(p.get("period", 14)))
            elif name == "macd":
                out.update({f"macd_{k}": v for k, v in ind.macd(c, int(p.get("fast", 12)), int(p.get("slow", 26)),
                                                                 int(p.get("signal", 9))).items()})
            elif name == "bollinger":
                bb = ind.bollinger(c, int(p.get("window", 20)), float(p.get("num_std", 2.0)))
                out.update({f"bb_{k}": v for k, v in bb.items()})
            elif name == "atr":
                out["atr"] = ind.atr(h["high"], h["low"], c, int(p.get("period", 14)))
            elif name == "hist_vol":
                out["hist_vol"] = ind.historical_volatility(c, int(p.get("window", 20)))
            elif name == "momentum":
                out["momentum"] = ind.momentum(c, int(p.get("window", 63)))
            elif name == "roc":
                out["roc"] = ind.rate_of_change(c, int(p.get("window", 10)))
            elif name == "obv":
                out["obv"] = ind.on_balance_volume(c, h["volume"])
            elif name == "volume_z":
                out["volume_z"] = ind.volume_zscore(h["volume"], int(p.get("window", 20)))
        except (ValueError, TypeError) as exc:
            raise ApiError(f"Invalid parameters for {name}: {exc}", 422, "validation_error")
    rounded = {k: [round_or_none(x, 6) for x in v] for k, v in out.items()}
    return {"symbol": h["symbol"], "name": h["name"], "dates": h["dates"], "close": [round_or_none(x, 6) for x in c],
            "open": h["open"] if h["has_ohlc"] else None, "high": h["high"] if h["has_ohlc"] else None,
            "low": h["low"] if h["has_ohlc"] else None, "volume": h["volume"] if h["has_volume"] else None,
            "indicators": rounded, "unavailable": unavailable, "as_of": h["as_of"], "source": h["source"],
            "data_nature": h["data_nature"], "timeliness": h["timeliness"], "adjusted": True}


def signal_scan() -> list[dict]:
    """Rule-based technical conditions for every asset with enough history (as of the latest bar)."""
    rows = []
    for a in db.session.execute(select(Asset).where(Asset.is_active.is_(True)).order_by(Asset.symbol)).scalars():
        h = history(a.symbol, date.today() - timedelta(days=800))
        c = h["close"]
        if len(c) < 210:
            continue
        r = ind.rsi(c, 14)[-1]
        s50, s200 = ind.sma(c, 50), ind.sma(c, 200)
        bb = ind.bollinger(c)["percent_b"][-1]
        hist = ind.macd(c)["histogram"]
        vol = ind.historical_volatility(c, 20)
        recent_vol = [v for v in vol[-252:] if v is not None]
        vol_z = (vol[-1] - mean(recent_vol)) / stdev(recent_vol) if len(recent_vol) > 30 and stdev(recent_vol) > 0 else None
        signals = []
        if r is not None and r < 30:
            signals.append("RSI oversold (<30)")
        if r is not None and r > 70:
            signals.append("RSI overbought (>70)")
        if s50[-2] is not None and s200[-2] is not None:
            if s50[-2] <= s200[-2] and s50[-1] > s200[-1]:
                signals.append("Golden cross (50d above 200d)")
            if s50[-2] >= s200[-2] and s50[-1] < s200[-1]:
                signals.append("Death cross (50d below 200d)")
        if hist[-2] is not None and hist[-1] is not None and (hist[-2] < 0) != (hist[-1] < 0):
            signals.append("MACD histogram crossed " + ("above" if hist[-1] > 0 else "below") + " zero")
        if bb is not None and bb < 0:
            signals.append("Close below lower Bollinger band")
        if bb is not None and bb > 1:
            signals.append("Close above upper Bollinger band")
        if vol_z is not None and vol_z > 2:
            signals.append(f"Volatility spike (z={vol_z:.1f})")
        rows.append({"symbol": a.symbol, "name": a.name, "as_of": h["as_of"], "close": round_or_none(c[-1], 4),
                     "rsi_14": round_or_none(r, 2), "above_sma200": (c[-1] > s200[-1]) if s200[-1] else None,
                     "trend": "up" if s50[-1] and s200[-1] and s50[-1] > s200[-1] else "down",
                     "percent_b": round_or_none(bb, 3), "vol_20d": round_or_none(vol[-1], 4),
                     "vol_zscore": round_or_none(vol_z, 2), "signals": signals, "source": h["source"],
                     "data_nature": h["data_nature"]})
    return rows


def unusual_volatility(threshold: float = 1.5) -> list[dict]:
    return sorted([r for r in signal_scan() if r["vol_zscore"] is not None and r["vol_zscore"] >= threshold],
                  key=lambda r: -r["vol_zscore"])


def factor_snapshot() -> list[dict]:
    rows = []
    for s in symbols_with_data(investable_only=False, min_obs=260):
        h = history(s, date.today() - timedelta(days=600))
        c = h["close"]
        if len(c) < 210:
            continue
        mom = c[-1] / c[-127] - 1 if len(c) > 127 else None
        vol = ind.historical_volatility(c, 63)[-1]
        s200 = ind.sma(c, 200)[-1]
        rows.append({"symbol": s, "momentum_126d": mom, "volatility_63d": vol, "above_trend": c[-1] > s200 if s200 else None,
                     "as_of": h["as_of"]})
    for key in ("momentum_126d", "volatility_63d"):
        vals = [r[key] for r in rows if r[key] is not None]
        if len(vals) > 1:
            m, sd = mean(vals), stdev(vals)
            for r in rows:
                r[key + "_z"] = round_or_none((r[key] - m) / sd, 3) if r[key] is not None and sd > 0 else None
    for r in rows:
        r["momentum_126d"] = round_or_none(r["momentum_126d"])
        r["volatility_63d"] = round_or_none(r["volatility_63d"])
        r["composite"] = round_or_none((r.get("momentum_126d_z") or 0) - 0.5 * (r.get("volatility_63d_z") or 0), 3)
    return sorted(rows, key=lambda r: -(r["composite"] or -99))


# ------------------------------------------------------------------- macro
def macro_series_list() -> list[dict]:
    out = []
    for m in db.session.execute(select(MacroSeries).order_by(MacroSeries.category, MacroSeries.code)).scalars():
        last = db.session.execute(select(MacroObservation.date, MacroObservation.value).where(
            MacroObservation.series_id == m.id).order_by(MacroObservation.date.desc()).limit(1)).first()
        n = db.session.scalar(select(func.count(MacroObservation.id)).where(MacroObservation.series_id == m.id))
        out.append({"code": m.code, "title": m.title, "units": m.units, "frequency": m.frequency, "category": m.category,
                    "last_value": last.value if last else None, "as_of": last.date if last else None, "observations": n,
                    "source": m.source.name if m.source else None, "data_nature": m.source.data_nature if m.source else None,
                    "retrieved_at": m.last_updated_at})
    return out


def macro_history(code: str, start: date | None = None) -> dict:
    m = db.session.execute(select(MacroSeries).where(MacroSeries.code == code)).scalar_one_or_none()
    if m is None:
        raise ApiError(f"Unknown macro series '{code}'.", 404, "not_found")
    q = select(MacroObservation.date, MacroObservation.value).where(MacroObservation.series_id == m.id)
    if start:
        q = q.where(MacroObservation.date >= start)
    rows = db.session.execute(q.order_by(MacroObservation.date)).all()
    return {"code": m.code, "title": m.title, "units": m.units, "frequency": m.frequency,
            "dates": [r.date for r in rows], "values": [r.value for r in rows], "as_of": rows[-1].date if rows else None,
            "source": m.source.name if m.source else None, "source_url": m.source.url if m.source else None}


def macro_latest(code: str):
    m = db.session.execute(select(MacroSeries).where(MacroSeries.code == code)).scalar_one_or_none()
    if m is None:
        return None
    r = db.session.execute(select(MacroObservation.date, MacroObservation.value).where(MacroObservation.series_id == m.id)
                           .order_by(MacroObservation.date.desc()).limit(1)).first()
    return {"value": r.value, "as_of": r.date, "source": m.source.name if m.source else None} if r else None


def macro_highlights() -> dict:
    out = {}
    for code in ("UST_3M", "UST_2Y", "UST_10Y", "US_UNEMPLOYMENT", "FX_EURUSD", "US_GDP_GROWTH"):
        out[code] = macro_latest(code)
    if out.get("UST_10Y") and out.get("UST_2Y"):
        out["SPREAD_2S10S"] = {"value": round(out["UST_10Y"]["value"] - out["UST_2Y"]["value"], 3),
                               "as_of": min(out["UST_10Y"]["as_of"], out["UST_2Y"]["as_of"]), "source": "derived from U.S. Treasury"}
    cpi = macro_history("US_CPI_U") if db.session.execute(select(MacroSeries).where(MacroSeries.code == "US_CPI_U")).first() else None
    if cpi and len(cpi["values"]) >= 13:
        out["CPI_YOY"] = {"value": round((cpi["values"][-1] / cpi["values"][-13] - 1) * 100, 2), "as_of": cpi["dates"][-1],
                          "source": "derived from BLS CPI-U"}
    return out


def risk_free_rate() -> dict:
    r = macro_latest("UST_3M")
    if r:
        return {"rate": r["value"] / 100.0, "as_of": r["as_of"], "source": "U.S. Treasury 3-month par yield"}
    return {"rate": 0.0, "as_of": None, "source": "unavailable - 0% assumed (load U.S. Treasury data)"}


def yield_changes(start: date | None = None) -> dict:
    """Daily changes of the 10Y yield (decimal) keyed by date - used for empirical rate sensitivities."""
    h = macro_history("UST_10Y", start)
    return {d: (b - a) / 100.0 for d, a, b in zip(h["dates"][1:], h["values"][:-1], h["values"][1:])}


# ----------------------------------------------------------------- companies
def company_list() -> list[dict]:
    rows = db.session.execute(select(Company).order_by(Company.ticker)).scalars().all()
    return [{"ticker": c.ticker, "name": c.name, "cik": c.cik, "sic_description": c.sic_description,
             "exchanges": c.exchanges, "fetched_at": c.fetched_at} for c in rows]


def fundamentals(ticker: str) -> dict:
    c = db.session.execute(select(Company).where(Company.ticker == ticker.upper())).scalar_one_or_none()
    if c is None:
        raise ApiError(f"No SEC fundamentals stored for '{ticker}'. Refresh company data first.", 404, "not_found")
    facts = db.session.execute(select(CompanyFact).where(CompanyFact.company_id == c.id)).scalars().all()
    annual: dict = {}
    quarterly: dict = {}
    for f in facts:
        fr = f.frame or ""
        if len(fr) == 6 and fr.startswith("CY"):                       # annual duration (e.g. CY2025)
            annual.setdefault(f.concept, {})[int(fr[2:6])] = f
        elif fr.startswith("CY") and fr.endswith("Q4I"):                  # instant at year end
            annual.setdefault(f.concept, {})[int(fr[2:6])] = f
        elif len(fr) == 8 and fr[6] == "Q":                              # quarterly duration (CY2025Q3)
            quarterly.setdefault(f.concept, []).append(f)
    years = sorted({y for d in annual.values() for y in d})
    latest_year = years[-1] if years else None

    def val(concept, year):
        f = annual.get(concept, {}).get(year)
        return f.value if f else None

    metrics, table = {}, []
    for y in years[-5:]:
        row = {"year": y}
        for concept in ("Revenue", "NetIncome", "OperatingIncome", "TotalAssets", "TotalLiabilities", "StockholdersEquity",
                        "CashAndEquivalents", "OperatingCashFlow", "LongTermDebt", "EPSDiluted"):
            row[concept] = val(concept, y)
        rev, ni, oi, eq, li = row["Revenue"], row["NetIncome"], row["OperatingIncome"], row["StockholdersEquity"], row["TotalLiabilities"]
        row["net_margin"] = round_or_none(ni / rev, 4) if rev and ni is not None else None
        row["operating_margin"] = round_or_none(oi / rev, 4) if rev and oi is not None else None
        row["return_on_equity"] = round_or_none(ni / eq, 4) if eq and ni is not None else None
        row["liabilities_to_equity"] = round_or_none(li / eq, 4) if eq and li is not None else None
        prev = val("Revenue", y - 1)
        row["revenue_growth"] = round_or_none(rev / prev - 1, 4) if rev and prev else None
        table.append(row)
    if table:
        metrics = table[-1]
    q_rev = sorted(quarterly.get("Revenue", []), key=lambda f: f.period_end)[-12:]
    sample = annual.get("Revenue", {}).get(latest_year) if latest_year else None
    return {"ticker": c.ticker, "name": c.name, "cik": c.cik, "sic_description": c.sic_description, "exchanges": c.exchanges,
            "fiscal_year_end": c.fiscal_year_end, "latest": metrics, "annual": table,
            "quarterly_revenue": [{"frame": f.frame, "period_end": f.period_end, "value": f.value} for f in q_rev],
            "source": "SEC EDGAR XBRL company facts (frame-deduplicated)", "fetched_at": c.fetched_at,
            "latest_filing": {"form": sample.form, "filed": sample.filed, "accession": sample.accession} if sample else None,
            "notes": "Calendar-year frames (CYyyyy) are SEC-normalised periods and may differ from fiscal years."}


def data_freshness() -> list[dict]:
    rows = []
    for s in db.session.execute(select(DataSource).order_by(DataSource.category, DataSource.name)).scalars():
        rows.append({"key": s.key, "name": s.name, "category": s.category, "data_nature": s.data_nature,
                     "timeliness": s.timeliness, "last_success_at": s.last_success_at, "last_status": s.last_status,
                     "health_status": s.health_status, "record_count": s.record_count})
    return rows
