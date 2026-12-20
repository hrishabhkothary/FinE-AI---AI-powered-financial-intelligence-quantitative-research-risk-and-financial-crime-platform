"""Portfolio management: CRUD, trades / paper trades, holdings, valuation, performance, allocation."""
from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import select

from ..engines.backtesting.metrics import relative_metrics
from ..engines.portfolio import analytics as pa
from ..engines.quantitative.mathx import cumulative_index, drawdown_series, round_or_none
from ..extensions import db
from ..models import Asset, Portfolio, PortfolioHolding, PortfolioTrade, utcnow
from ..utilities.http import ApiError
from . import market_service as ms
from .common import audit, get_setting

TYPES = ("model", "paper")


def _check_access(p: Portfolio, user, write: bool = False) -> None:
    if p.owner_id != user.id and user.role_name != "admin":
        raise ApiError("You do not have access to this portfolio.", 403, "forbidden")


def get_portfolio(pid: int, user, write: bool = False) -> Portfolio:
    p = db.session.get(Portfolio, pid)
    if p is None or p.is_archived:
        raise ApiError(f"Portfolio {pid} not found.", 404, "not_found")
    _check_access(p, user, write)
    return p


def list_portfolios(user) -> list[dict]:
    q = select(Portfolio).where(Portfolio.is_archived.is_(False))
    if user.role_name not in ("admin",):
        q = q.where(Portfolio.owner_id == user.id)
    return [{"id": p.id, "name": p.name, "type": p.portfolio_type, "description": p.description,
             "benchmark": p.benchmark.symbol if p.benchmark else None, "positions": sum(1 for h in p.holdings if h.quantity > 0),
             "cash_balance": round(p.cash_balance, 2), "created_at": p.created_at, "owner_id": p.owner_id}
            for p in db.session.execute(q.order_by(Portfolio.id)).scalars()]


def create_portfolio(user, name: str, description: str = "", portfolio_type: str = "model",
                     benchmark_symbol: str | None = None, initial_cash: float = 0.0) -> Portfolio:
    if portfolio_type not in TYPES:
        raise ApiError("portfolio_type must be 'model' or 'paper'.", 422, "validation_error")
    if db.session.execute(select(Portfolio).where(Portfolio.owner_id == user.id, Portfolio.name == name,
                                                  Portfolio.is_archived.is_(False))).first():
        raise ApiError(f"You already have a portfolio named '{name}'.", 409, "duplicate")
    bench = ms.get_asset(benchmark_symbol or get_setting("benchmark_symbol", "VTI"))
    if portfolio_type == "paper" and not 1_000 <= initial_cash <= 1e9:
        raise ApiError("Paper portfolios need initial_cash between 1,000 and 1,000,000,000.", 422, "validation_error")
    p = Portfolio(name=name, description=description, owner_id=user.id, portfolio_type=portfolio_type,
                  benchmark_asset_id=bench.id, initial_cash=initial_cash if portfolio_type == "paper" else 0.0,
                  cash_balance=initial_cash if portfolio_type == "paper" else 0.0)
    db.session.add(p)
    db.session.flush()
    audit("portfolio.create", "portfolio", p.id, {"name": name, "type": portfolio_type})
    db.session.commit()
    return p


def archive_portfolio(pid: int, user) -> None:
    p = get_portfolio(pid, user, write=True)
    p.is_archived = True
    audit("portfolio.archive", "portfolio", pid)
    db.session.commit()


def _trade_dicts(p: Portfolio) -> list[dict]:
    return [{"id": t.id, "asset_id": t.asset_id, "side": t.side, "quantity": t.quantity, "price": t.price,
             "fees": t.fees, "trade_date": t.trade_date} for t in p.trades]


def recompute_holdings(p: Portfolio) -> dict:
    book = pa.positions_from_trades(_trade_dicts(p))  # raises PortfolioError on inconsistency
    existing = {h.asset_id: h for h in p.holdings}
    for aid, pos in book.items():
        h = existing.get(aid)
        if h is None:
            h = PortfolioHolding(asset_id=aid)
            p.holdings.append(h)
        h.quantity, h.avg_cost, h.realized_pnl = pos["quantity"], pos["avg_cost"], pos["realized_pnl"]
        h.total_fees, h.first_trade_date = pos["total_fees"], pos["first_trade_date"]
    for aid, h in existing.items():
        if aid not in book:
            p.holdings.remove(h)
    return book


def add_trade(pid: int, user, symbol: str, side: str, quantity: float, trade_date: date | None = None,
              price: float | None = None, fees: float = 0.0, notes: str = "", paper: bool = False) -> dict:
    p = get_portfolio(pid, user, write=True)
    side = side.upper()
    if side not in ("BUY", "SELL"):
        raise ApiError("side must be BUY or SELL.", 422, "validation_error")
    if not 0 < quantity <= 1e12:
        raise ApiError("quantity must be positive.", 422, "validation_error")
    if fees < 0:
        raise ApiError("fees cannot be negative.", 422, "validation_error")
    a = ms.get_asset(symbol)
    if not a.investable:
        raise ApiError(f"{a.symbol} is an index/benchmark series and cannot be held.", 422, "not_investable")
    h = ms.history(a.symbol)
    if not h["dates"]:
        raise ApiError(f"No prices stored for {a.symbol}.", 409, "no_data")
    paper = paper or p.portfolio_type == "paper"
    if paper:  # simulated fill at the latest stored (end-of-day, adjusted) close - never a real order
        trade_date, price = h["dates"][-1], h["close"][-1]
        price_source = f"Simulated fill at latest stored adjusted close {trade_date} ({h['source']})"
    else:
        trade_date = trade_date or h["dates"][-1]
        if trade_date > date.today():
            raise ApiError("trade_date cannot be in the future.", 422, "validation_error")
        if trade_date < h["dates"][0]:
            raise ApiError(f"No price history for {a.symbol} before {h['dates'][0]}.", 422, "validation_error")
        if price is None:
            px = None
            for d, c in zip(h["dates"], h["close"]):
                if d <= trade_date:
                    px = c
            price = px
            price_source = f"Adjusted close on/before {trade_date} ({h['source']})"
        else:
            price_source = "User-entered price"
        if price is None or price <= 0:
            raise ApiError("price must be positive.", 422, "validation_error")
    notional = quantity * price
    if paper:
        if side == "BUY" and notional + fees > p.cash_balance + 1e-6:
            raise ApiError(f"Insufficient paper cash: need {notional + fees:,.2f}, available {p.cash_balance:,.2f}.",
                           422, "insufficient_cash")
    t = PortfolioTrade(portfolio_id=p.id, asset_id=a.id, side=side, quantity=quantity, price=price, fees=fees,
                       trade_date=trade_date, is_paper=paper, price_source=price_source, notes=notes[:400],
                       created_by=user.id)
    p.trades.append(t)  # through the relationship so the replay below always sees this trade
    db.session.flush()
    try:
        recompute_holdings(p)
    except pa.PortfolioError as exc:
        db.session.rollback()
        raise ApiError(str(exc), 422, "invalid_trade")
    if paper:
        p.cash_balance += (-1 if side == "BUY" else 1) * notional - fees
    p.updated_at = utcnow()
    audit("portfolio.trade", "portfolio", p.id, {"symbol": a.symbol, "side": side, "quantity": quantity,
                                                 "price": round(price, 6), "paper": paper})
    db.session.commit()
    return {"id": t.id, "symbol": a.symbol, "side": side, "quantity": quantity, "price": round(price, 6),
            "trade_date": trade_date, "fees": fees, "paper": paper, "price_source": price_source}


def delete_trade(pid: int, trade_id: int, user) -> None:
    p = get_portfolio(pid, user, write=True)
    t = db.session.get(PortfolioTrade, trade_id)
    if t is None or t.portfolio_id != p.id:
        raise ApiError("Trade not found.", 404, "not_found")
    if t.is_paper:
        raise ApiError("Paper trades are part of the simulated cash ledger and cannot be deleted; place an offsetting trade.",
                       409, "immutable")
    p.trades.remove(t)  # delete-orphan cascade removes the row; the collection stays consistent
    db.session.flush()
    try:
        recompute_holdings(p)
    except pa.PortfolioError as exc:
        db.session.rollback()
        raise ApiError(f"Deleting this trade would make the position history inconsistent: {exc}", 409, "invalid_trade")
    audit("portfolio.trade_delete", "portfolio", p.id, {"trade_id": trade_id})
    db.session.commit()


def list_trades(pid: int, user) -> list[dict]:
    p = get_portfolio(pid, user)
    return [{"id": t.id, "symbol": t.asset.symbol, "side": t.side, "quantity": t.quantity, "price": round(t.price, 6),
             "fees": t.fees, "trade_date": t.trade_date, "paper": t.is_paper, "price_source": t.price_source, "notes": t.notes}
            for t in sorted(p.trades, key=lambda x: (x.trade_date, x.id), reverse=True)]


def snapshot(pid: int, user) -> dict:
    """Current holdings, P&L, allocation and concentration (latest stored prices)."""
    p = get_portfolio(pid, user)
    rows, values, meta, warnings = [], {}, {}, []
    total_mv = total_cost = unreal = realized = 0.0
    day_pnl = 0.0
    as_of_dates = []
    for h in p.holdings:
        s = ms.asset_summary(h.asset)
        realized += h.realized_pnl
        if h.quantity <= 0:
            continue
        last = s.get("last_adjusted")
        if last is None:
            warnings.append(f"No price for {h.asset.symbol}")
            continue
        mv = h.quantity * last
        cost = h.quantity * h.avg_cost
        values[h.asset_id] = mv
        meta[h.asset_id] = {"symbol": h.asset.symbol, "asset_class": h.asset.asset_class, "sector": h.asset.sector,
                            "currency": "EUR" if h.asset.fx_exposure else h.asset.currency}
        chg = s.get("change_1d")
        if chg is not None:
            day_pnl += mv - mv / (1 + chg)
        if s.get("stale"):
            warnings.append(f"{h.asset.symbol} price is stale (as of {s['as_of']})")
        as_of_dates.append(s["as_of"])
        total_mv += mv
        total_cost += cost
        unreal += mv - cost
        rows.append({"symbol": h.asset.symbol, "name": h.asset.name, "asset_class": h.asset.asset_class,
                     "sector": h.asset.sector, "quantity": round(h.quantity, 6), "avg_cost": round(h.avg_cost, 6),
                     "last_price": round(last, 6), "market_value": round(mv, 2), "cost_basis": round(cost, 2),
                     "unrealized_pnl": round(mv - cost, 2), "unrealized_pct": round_or_none((mv - cost) / cost if cost else None),
                     "realized_pnl": round(h.realized_pnl, 2), "change_1d": chg, "as_of": s["as_of"],
                     "source": s.get("source"), "data_nature": s.get("data_nature")})
    for r in rows:
        r["weight"] = round(r["market_value"] / total_mv, 6) if total_mv else 0.0
    rows.sort(key=lambda r: -r["market_value"])
    total_value = total_mv + p.cash_balance
    return {"portfolio": {"id": p.id, "name": p.name, "type": p.portfolio_type, "description": p.description,
                          "benchmark": p.benchmark.symbol if p.benchmark else None, "base_currency": p.base_currency,
                          "initial_cash": p.initial_cash},
            "holdings": rows, "cash_balance": round(p.cash_balance, 2), "market_value": round(total_mv, 2),
            "total_value": round(total_value, 2), "cost_basis": round(total_cost, 2), "unrealized_pnl": round(unreal, 2),
            "realized_pnl": round(realized, 2), "day_pnl_estimate": round(day_pnl, 2),
            "allocation": pa.allocation(values, meta), "concentration": pa.concentration([r["weight"] for r in rows]),
            "as_of": max(as_of_dates) if as_of_dates else None, "oldest_price_date": min(as_of_dates) if as_of_dates else None,
            "warnings": warnings,
            "valuation_basis": "Latest stored end-of-day adjusted close per asset (not real-time)."}


def timeseries(pid: int, user, start: date | None = None) -> dict:
    """Daily valuation, time-weighted return index, drawdown and benchmark comparison."""
    p = get_portfolio(pid, user)
    trades = _trade_dicts(p)
    if not trades:
        return {"dates": [], "message": "Portfolio has no trades yet."}
    first = min(t["trade_date"] for t in trades)
    start = max(start or first, first)
    syms = {t.asset_id: t.asset.symbol for t in p.trades}
    bench = p.benchmark.symbol if p.benchmark else None
    all_syms = sorted(set(syms.values()) | ({bench} if bench else set()))
    dates, closes, meta = ms.calendar_closes(all_syms, start - timedelta(days=7), None, calendar_symbol=bench)
    if len(dates) < 2:
        return {"dates": [], "message": "Not enough price history."}
    prices = {aid: closes[s] for aid, s in syms.items()}
    qty = pa.quantity_timeline(trades, dates)
    cash = pa.cash_timeline(trades, dates, p.initial_cash) if p.portfolio_type == "paper" else None
    values = pa.valuation(dates, prices, qty, cash)
    rets = pa.holdings_returns(dates, prices, qty, cash)
    keep = [i for i, d in enumerate(dates) if d >= start]
    i0 = keep[0]
    dates_k, values_k = dates[i0:], values[i0:]
    rets_k = rets[i0:]
    index = cumulative_index(rets_k, 100.0)
    out = {"dates": dates_k, "value": [round(v, 2) for v in values_k], "index": [round(v, 4) for v in index],
           "drawdown": [round(v, 6) for v in drawdown_series(index)], "period_returns": pa.period_returns(dates_k, index),
           "method": "Holdings-based time-weighted daily returns (cash flows from trades excluded); prices forward-filled "
                     "on the benchmark's trading calendar."}
    if bench and closes.get(bench) and all(x is not None for x in closes[bench][i0:]):
        b = closes[bench][i0:]
        bidx = [100.0 * x / b[0] for x in b]
        out["benchmark"] = {"symbol": bench, "index": [round(v, 4) for v in bidx],
                            "period_returns": pa.period_returns(dates_k, bidx)}
        if len(index) > 25:
            out["relative"] = relative_metrics(index, bidx, ms.risk_free_rate()["rate"])
    return out


def risk_inputs(pid: int, user, lookback: int = 252) -> dict:
    """Current positions + aligned daily return history (shared with the risk engine)."""
    snap = snapshot(pid, user)
    if not snap["holdings"]:
        raise ApiError("Portfolio has no open positions to analyse.", 409, "empty_portfolio")
    syms = [h["symbol"] for h in snap["holdings"]]
    bench = snap["portfolio"]["benchmark"]
    if bench and bench not in syms and bench not in ms.symbols_with_data(investable_only=False, min_obs=30):
        bench = None  # benchmark has no stored prices (for example after an offline setup): analyse the holdings alone
    all_syms = sorted(set(syms) | ({bench} if bench else set()))
    dates, closes, meta = ms.calendar_closes(all_syms, date.today() - timedelta(days=int(lookback * 1.6) + 30), None,
                                             calendar_symbol=bench)
    rdates, rets = pa.aligned_returns(dates, {s: closes[s] for s in all_syms}, lookback)
    if len(rdates) < 30:
        raise ApiError(f"Only {len(rdates)} aligned return observations are available (need >= 30).", 409, "insufficient_data")
    return {"snapshot": snap, "symbols": syms, "benchmark": bench, "dates": rdates, "returns": rets, "meta": meta}


def create_from_weights(user, name: str, weights: dict, capital: float, description: str = "") -> dict:
    if not 1_000 <= capital <= 1e10:
        raise ApiError("capital must be between 1,000 and 10,000,000,000.", 422, "validation_error")
    tot = sum(weights.values())
    if abs(tot - 1.0) > 0.02:
        raise ApiError("Weights must sum to 1.", 422, "validation_error")
    p = create_portfolio(user, name, description or "Created from an optimisation result", "model")
    for sym, w in weights.items():
        if w <= 1e-6:
            continue
        h = ms.history(sym)
        px = h["close"][-1]
        add_trade(p.id, user, sym, "BUY", round(capital * w / px, 6), h["dates"][-1], px, 0.0, "Initial allocation")
    return {"id": p.id, "name": p.name}


def asset_for(symbol: str) -> Asset:
    return ms.get_asset(symbol)
