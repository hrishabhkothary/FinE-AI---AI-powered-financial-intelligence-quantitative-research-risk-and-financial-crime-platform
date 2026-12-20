"""Unit tests: portfolio accounting, optimisation, VaR/ES, stress testing and credit risk."""
import math
import random
from datetime import date, timedelta

import pytest

from app.engines.portfolio import analytics as pa
from app.engines.portfolio import optimizer as opt
from app.engines.quantitative import mathx as mx
from app.engines.risk import credit as cr
from app.engines.risk import stress as st
from app.engines.risk import var as rv


def returns(n=500, k=4, seed=1):
    rng = random.Random(seed)
    common = [rng.gauss(0, 0.01) for _ in range(n)]
    return [[0.0003 * (j + 1) + 0.6 * common[t] + rng.gauss(0, 0.006 + 0.004 * j) for t in range(n)] for j in range(k)]


# ------------------------------------------------------------------ accounting
def test_average_cost_positions_and_realized_pnl():
    d = date(2024, 1, 2)
    trades = [{"id": 1, "asset_id": 1, "side": "BUY", "quantity": 10, "price": 100, "fees": 10, "trade_date": d},
              {"id": 2, "asset_id": 1, "side": "BUY", "quantity": 10, "price": 120, "fees": 0, "trade_date": d + timedelta(1)},
              {"id": 3, "asset_id": 1, "side": "SELL", "quantity": 5, "price": 130, "fees": 5, "trade_date": d + timedelta(2)}]
    p = pa.positions_from_trades(trades)[1]
    assert p["quantity"] == pytest.approx(15)
    assert p["avg_cost"] == pytest.approx((1000 + 10 + 1200) / 20)
    assert p["realized_pnl"] == pytest.approx((130 - 110.5) * 5 - 5)
    with pytest.raises(pa.PortfolioError):
        pa.positions_from_trades(trades + [{"id": 4, "asset_id": 1, "side": "SELL", "quantity": 100, "price": 1, "fees": 0, "trade_date": d + timedelta(3)}])


def test_holdings_returns_exclude_cash_flows():
    dates = [date(2024, 1, 1) + timedelta(days=i) for i in range(4)]
    prices = {1: [100.0, 110.0, 110.0, 121.0]}
    trades = [{"asset_id": 1, "side": "BUY", "quantity": 1, "price": 100, "trade_date": dates[0]},
              {"asset_id": 1, "side": "BUY", "quantity": 9, "price": 110, "trade_date": dates[2]}]
    q = pa.quantity_timeline(trades, dates)
    assert q[1] == [1, 1, 10, 10]
    r = pa.holdings_returns(dates, prices, q)
    assert r == pytest.approx([0.10, 0.0, 0.10])  # buying more on day 3 is not a return


def test_allocation_and_concentration():
    alloc = pa.allocation({1: 60.0, 2: 40.0}, {1: {"symbol": "A", "asset_class": "equity", "sector": "Tech"},
                                              2: {"symbol": "B", "asset_class": "fx", "sector": "Currency"}})
    assert alloc["asset"][0] == {"name": "A", "weight": 0.6}
    c = pa.concentration([0.6, 0.4])
    assert c["hhi"] == pytest.approx(0.52) and c["effective_n"] == pytest.approx(1 / 0.52, rel=1e-3)


# ------------------------------------------------------------------ optimisation
def test_projection_onto_bounded_simplex():
    w = opt.project_bounded_simplex([0.9, 0.5, -0.2], [0, 0, 0], [0.6, 0.6, 0.6])
    assert sum(w) == pytest.approx(1.0) and all(0 <= x <= 0.6 + 1e-12 for x in w)
    with pytest.raises(opt.OptimizationError):
        opt.project_bounded_simplex([0.3, 0.3], [0, 0], [0.4, 0.4])


@pytest.mark.parametrize("method", opt.METHODS)
def test_optimizers_respect_constraints(method):
    r = opt.optimize(["A", "B", "C", "D"], returns(), method, 0.05, 0.5, 0.02)
    w = list(r["weights"].values())
    assert sum(w) == pytest.approx(1.0, abs=1e-5)  # weights are reported rounded to 6 dp
    assert all(0.05 - 1e-6 <= x <= 0.5 + 1e-6 for x in w)
    assert r["frontier"] and r["assumptions"]


def test_min_variance_beats_equal_weight_and_risk_parity_equalises():
    rets = returns()
    mv = opt.optimize(list("ABCD"), rets, "min_variance")
    ew = opt.optimize(list("ABCD"), rets, "equal_weight")
    assert mv["volatility"] <= ew["volatility"] + 1e-9
    rp = opt.optimize(list("ABCD"), rets, "risk_parity")
    rc = [a["risk_contribution"] for a in rp["assets"]]
    assert max(rc) - min(rc) < 0.01
    ms = opt.optimize(list("ABCD"), rets, "max_sharpe", risk_free=0.0)
    assert ms["sharpe"] >= ew["sharpe"] - 1e-9


def test_optimizer_rejects_infeasible_or_short_inputs():
    with pytest.raises(opt.OptimizationError):
        opt.optimize(["A", "B"], returns(k=2), "min_variance", 0.0, 0.3)
    with pytest.raises(opt.OptimizationError):
        opt.optimize(["A", "B"], [r[:30] for r in returns(k=2)], "min_variance")


# ------------------------------------------------------------------ VaR / ES
def test_parametric_var_matches_closed_form():
    r = rv.parametric_var_es(0.0, 0.01, 0.99, 1)
    assert r["var"] == pytest.approx(2.326348 * 0.01, rel=1e-5)
    assert r["es"] == pytest.approx(0.01 * mx.norm_pdf(2.326348) / 0.01, rel=1e-4)
    assert rv.parametric_var_es(0.0, 0.01, 0.95, 4)["var"] == pytest.approx(2 * 1.644854 * 0.01, rel=1e-5)


def test_historical_var_es_ordering_and_known_sample():
    sample = [-0.05, -0.04, -0.03] + [0.001 * i for i in range(97)]
    h = rv.historical_var_es(sample, 0.98)  # 2% quantile interpolates between -0.04 and -0.03
    assert h["var"] == pytest.approx(0.0302, abs=1e-9)
    assert h["es"] >= h["var"]


def test_monte_carlo_close_to_parametric_for_gaussian_inputs():
    cov = [[0.0001, 0.00003], [0.00003, 0.0004]]
    w = [0.6, 0.4]
    sig = math.sqrt(mx.quad_form(w, cov))
    mc = rv.monte_carlo_var_es([0, 0], cov, w, 0.95, 1, 40_000, seed=3)
    assert mc["var"] == pytest.approx(1.644854 * sig, rel=0.05)
    assert sum(mc["histogram"]["counts"]) == 40_000


def test_risk_contributions_sum_to_one():
    rets = returns(k=3)
    cov = mx.covariance_matrix(rets)
    rc = rv.risk_contributions([0.5, 0.3, 0.2], cov, ["A", "B", "C"])
    assert sum(r["pct_of_risk"] for r in rc) == pytest.approx(1.0, abs=1e-5)


def test_var_backtest_counts_exceptions():
    rng = random.Random(9)
    r = [rng.gauss(0, 0.01) for _ in range(800)]
    bt = rv.var_backtest(r, 0.95, 250)
    assert bt["available"] and 0.02 < bt["exception_rate"] < 0.09


# ------------------------------------------------------------------ stress
POS = [{"symbol": "EQ", "value": 600.0, "asset_class": "equity", "sector": "Technology", "beta": 1.2},
       {"symbol": "BOND", "value": 300.0, "asset_class": "etf", "sector": "Bonds", "beta": 0.1, "duration_years": 6.0},
       {"symbol": "EUR", "value": 100.0, "asset_class": "fx", "sector": "Currency", "beta": 0.0, "fx_exposure": 1.0}]


def test_market_decline_scales_with_beta():
    r = st.apply_scenario(POS, {"type": "market_decline", "shock_pct": -0.2})
    eq = next(p for p in r["positions"] if p["symbol"] == "EQ")
    assert eq["pnl"] == pytest.approx(600 * 1.2 * -0.2)


def test_rate_fx_sector_and_custom_shocks():
    assert next(p for p in st.apply_scenario(POS, {"type": "rate_shock", "bps": 100})["positions"] if p["symbol"] == "BOND")["pnl"] \
        == pytest.approx(300 * -6.0 * 0.01)
    fx = st.apply_scenario(POS, {"type": "fx_shock", "usd_move_pct": 0.10})
    assert fx["pnl"] == pytest.approx(100 * (-0.10 / 1.10), abs=0.01)
    assert st.apply_scenario(POS, {"type": "sector_shock", "sector": "Technology", "shock_pct": -0.25})["pnl"] == pytest.approx(-150)
    with pytest.raises(st.StressError):
        st.apply_scenario(POS, {"type": "custom", "shocks": {"EQ": -3.0}})
    with pytest.raises(st.StressError):
        st.apply_scenario(POS, {"type": "nonsense"})


def test_historical_window_replays_worst_period():
    pos = [dict(POS[0], returns=[0.01] * 30 + [-0.02] * 10 + [0.01] * 30)]
    r = st.apply_scenario(pos, {"type": "historical_window", "window_days": 10})
    assert r["pnl_pct"] == pytest.approx((0.98 ** 10) - 1, abs=1e-6)


# ------------------------------------------------------------------ credit
GERMAN_LINES = """A11 6 A34 A43 1169 A65 A75 4 A93 A101 4 A121 67 A143 A152 2 A173 1 A192 A201 1
A12 48 A32 A43 5951 A61 A73 2 A92 A101 2 A121 22 A143 A152 1 A173 1 A191 A201 2"""


def test_parse_german_and_exclude_protected_attributes():
    rows = cr.parse_german(GERMAN_LINES)
    assert [r["default_flag"] for r in rows] == [0, 1]
    enc = cr.build_encoder(rows)
    assert not any(n.startswith(("personal_status_sex", "foreign_worker")) for n in enc["feature_names"])
    assert len(cr.encode(rows, enc)[0]) == len(enc["feature_names"])
    with pytest.raises(cr.CreditDataError):
        cr.parse_german("A11 6 A34")


def test_grades_ecl_and_ks():
    grades = [cr.grade_for(p) for p in (0.01, 0.03, 0.07, 0.15, 0.3, 0.45, 0.8)]
    assert grades == ["G1", "G2", "G3", "G4", "G5", "G6", "G7"]
    assert cr.expected_credit_loss(0.1, 0.45, 1000) == pytest.approx(45.0)
    assert cr.ks_statistic([0, 0, 1, 1], [0.1, 0.2, 0.8, 0.9]) == pytest.approx(1.0)
    s = cr.portfolio_ecl_summary([{"risk_grade": "G1", "ead": 100, "ecl": 1, "pd": 0.01, "default_flag": 0},
                                  {"risk_grade": "G7", "ead": 100, "ecl": 30, "pd": 0.6, "default_flag": 1}])
    assert s["total_ecl"] == 31 and s["by_grade"][1]["observed_default_rate"] == 1.0
