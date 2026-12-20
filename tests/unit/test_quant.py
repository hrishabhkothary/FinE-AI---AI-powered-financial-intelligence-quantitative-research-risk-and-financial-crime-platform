"""Unit tests: numerical primitives, technical indicators and the backtesting engine."""
import math
import random
import statistics
from datetime import date, timedelta

import pytest

from app.engines.backtesting.engine import BacktestConfig, BacktestError, run_backtest
from app.engines.backtesting.metrics import performance_metrics
from app.engines.backtesting.strategies import STRATEGIES, ParamError, get_strategy
from app.engines.quantitative import indicators as ind
from app.engines.quantitative import mathx as mx


def walk(n=600, seed=3, mu=0.0004, sig=0.015, start=100.0):
    rng = random.Random(seed)
    p = [start]
    for _ in range(n - 1):
        p.append(p[-1] * math.exp(rng.gauss(mu, sig)))
    return p


def ohlc(close, seed=5):
    rng = random.Random(seed)
    o = [c * (1 + rng.uniform(-0.004, 0.004)) for c in close]
    return {"open": o, "high": [max(a, b) * 1.006 for a, b in zip(o, close)], "low": [min(a, b) * 0.994 for a, b in zip(o, close)],
            "close": list(close), "has_ohlc": True}


DATES = [date(2020, 1, 1) + timedelta(days=i) for i in range(600)]


# ------------------------------------------------------------------ mathx
def test_descriptive_statistics_match_stdlib():
    xs = [1.5, 2.0, -0.3, 4.4, 2.2, 0.0, 3.1]
    assert mx.mean(xs) == pytest.approx(statistics.mean(xs))
    assert mx.stdev(xs) == pytest.approx(statistics.stdev(xs))
    assert mx.variance(xs, ddof=0) == pytest.approx(statistics.pvariance(xs))
    assert mx.median(xs) == pytest.approx(statistics.median(xs))


def test_quantile_matches_numpy_linear():
    np = pytest.importorskip("numpy")
    xs = walk(200)
    for q in (0.01, 0.05, 0.5, 0.95):
        assert mx.quantile(xs, q) == pytest.approx(float(np.quantile(xs, q)))


def test_linear_algebra_cholesky_solve_and_ols():
    a = [[4.0, 2.0, 0.6], [2.0, 3.0, 0.4], [0.6, 0.4, 2.0]]
    lower = mx.cholesky(a)
    rebuilt = mx.matmul(lower, mx.transpose(lower))
    assert all(rebuilt[i][j] == pytest.approx(a[i][j]) for i in range(3) for j in range(3))
    x = mx.solve(a, [1.0, 2.0, 3.0])
    assert mx.matvec(a, x) == pytest.approx([1.0, 2.0, 3.0])
    xs = [[i, i * i % 7] for i in range(30)]
    y = [2.0 + 0.5 * r[0] - 1.5 * r[1] for r in xs]
    fit = mx.ols(xs, y)
    assert fit["intercept"] == pytest.approx(2.0)
    assert fit["coef"] == pytest.approx([0.5, -1.5])
    assert fit["r2"] == pytest.approx(1.0)
    with pytest.raises(ValueError):
        mx.solve([[1.0, 2.0], [2.0, 4.0]], [1.0, 2.0])


def test_drawdown_and_cagr():
    eq = [100, 120, 90, 95, 130, 117]
    mdd = mx.max_drawdown(eq)
    assert mdd["max_drawdown"] == pytest.approx(-0.25)
    assert (mdd["peak_index"], mdd["trough_index"], mdd["recovery_index"]) == (1, 2, 4)
    assert mx.cagr(100, 121, 730.5) == pytest.approx(0.10, abs=1e-6)


def test_rank_percentile_handles_ties():
    assert mx.rank_percentile([3, 1, 3, 2]) == pytest.approx([5 / 6, 0.0, 5 / 6, 1 / 3])


# ------------------------------------------------------------------ indicators
def test_sma_ema_known_values():
    v = [1, 2, 3, 4, 5, 6]
    assert ind.sma(v, 3) == [None, None, 2.0, 3.0, 4.0, 5.0]
    e = ind.ema(v, 3)  # seeded with SMA(3)=2, alpha=0.5
    assert e[2] == pytest.approx(2.0) and e[3] == pytest.approx(3.0) and e[5] == pytest.approx(5.0)


def test_rsi_bounds_and_extremes():
    up = [float(i) for i in range(1, 40)]
    assert ind.rsi(up, 14)[-1] == pytest.approx(100.0)
    r = ind.rsi(walk(300), 14)
    assert all(0 <= x <= 100 for x in r if x is not None)
    assert r[13] is None and r[14] is not None


def test_bollinger_and_atr():
    c = walk(120)
    bb = ind.bollinger(c, 20, 2.0)
    i = 60
    win = c[i - 19:i + 1]
    sd = statistics.pstdev(win)
    assert bb["upper"][i] == pytest.approx(statistics.mean(win) + 2 * sd)
    assert bb["lower"][i] == pytest.approx(statistics.mean(win) - 2 * sd)
    h = [10, 11, 12, 11.5, 12.5]
    lo = [9, 9.5, 10.5, 10.8, 11.0]
    cl = [9.5, 10.8, 11.7, 11.0, 12.2]
    tr = ind.true_range(h, lo, cl)
    assert tr[1] == pytest.approx(max(11 - 9.5, abs(11 - 9.5), abs(9.5 - 9.5)))
    assert ind.atr(h, lo, cl, 2)[2] == pytest.approx((tr[1] + tr[2]) / 2)


@pytest.mark.parametrize("fn", [lambda v: ind.sma(v, 10), lambda v: ind.ema(v, 10), lambda v: ind.rsi(v, 14),
                                lambda v: ind.macd(v)["histogram"], lambda v: ind.bollinger(v)["upper"],
                                lambda v: ind.historical_volatility(v, 20), lambda v: ind.momentum(v, 30),
                                lambda v: ind.rolling_zscore(v, 20)])
def test_indicators_are_causal(fn):
    full = walk(400)
    a, b = fn(full), fn(full[:250])
    assert a[:250] == pytest.approx(b, nan_ok=True)


# ------------------------------------------------------------------ strategies / backtester
@pytest.mark.parametrize("key", sorted(STRATEGIES))
def test_no_lookahead_every_strategy(key):
    """Signals at bar t computed on truncated data must equal those computed on the full data."""
    s = get_strategy(key)
    p = s.validate({})
    syms = ["A", "B", "C"] if s.multi_asset else ["A"]
    full = {k: ohlc(walk(600, seed=i + 1)) for i, k in enumerate(syms)}
    cut = 420
    trunc = {k: {f: (v[:cut] if isinstance(v, list) else v) for f, v in d.items()} for k, d in full.items()}
    assert s.target_weights(full, p)[:cut] == s.target_weights(trunc, p)


def test_buy_and_hold_matches_price_path_net_of_costs():
    c = walk(300)
    cfg = BacktestConfig(initial_capital=10_000, commission_bps=0, slippage_bps=0, min_trade_weight=0)
    r = run_backtest({"A": {**ohlc(c), "open": list(c)}}, DATES[:300], get_strategy("buy_and_hold"), {}, cfg)
    # decided at bar 0's close, sized with that close, filled at bar 1's open (= c[1] here), capped by cash
    q = min(10_000 / c[0], 10_000 / c[1])
    assert r["equity"][-1] == pytest.approx(10_000 - q * c[1] + q * c[-1], rel=1e-6)
    costly = run_backtest({"A": {**ohlc(c), "open": list(c)}}, DATES[:300], get_strategy("buy_and_hold"), {},
                          BacktestConfig(initial_capital=10_000, commission_bps=50, slippage_bps=50))
    assert costly["equity"][-1] < r["equity"][-1]


def test_cash_never_negative_and_trades_recorded():
    s = get_strategy("sma_crossover")
    r = run_backtest({"A": ohlc(walk(600))}, DATES, s, s.validate({"fast": 10, "slow": 40}), BacktestConfig())
    assert min(r["equity"]) > 0
    assert all(0 <= e <= 1.0001 for e in r["exposure"])
    assert r["metrics"]["number_of_trades"] >= 1
    assert any("next bar" in a for a in r["assumptions"])


def test_stop_loss_fills_at_gap_open():
    c = [100.0] * 40 + [100.0] * 5 + [60.0] * 5
    bars = {"open": list(c), "high": [x * 1.01 for x in c], "low": [x * 0.99 for x in c], "close": list(c), "has_ohlc": True}
    bars["open"][45] = 60.0
    r = run_backtest({"A": bars}, DATES[:50], get_strategy("buy_and_hold"), {},
                     BacktestConfig(stop_loss_pct=0.10, commission_bps=0, slippage_bps=0))
    t = r["trades"][0]
    assert t["exit_reason"] == "stop_loss" and t["exit_price"] == pytest.approx(60.0)


def test_close_only_series_produce_warning():
    c = walk(120)
    r = run_backtest({"A": {"open": [None] * 120, "high": [None] * 120, "low": [None] * 120, "close": c, "has_ohlc": False}},
                     DATES[:120], get_strategy("momentum"), get_strategy("momentum").validate({"lookback": 20}), BacktestConfig())
    assert any("close prices only" in w for w in r["warnings"])


def test_backtest_input_validation():
    s = get_strategy("sma_crossover")
    with pytest.raises(ParamError):
        s.validate({"fast": 200, "slow": 50})
    with pytest.raises(BacktestError):
        run_backtest({"A": ohlc(walk(20))}, DATES[:20], s, s.validate({}), BacktestConfig())
    with pytest.raises(BacktestError):
        run_backtest({"A": ohlc(walk(300))}, DATES[:300], s, s.validate({}), BacktestConfig(commission_bps=900))
    with pytest.raises(BacktestError):
        run_backtest({"A": ohlc(walk(300)), "B": ohlc(walk(300))}, DATES[:300], s, s.validate({}), BacktestConfig())


def test_performance_metrics_definitions():
    eq = [100 * (1.001 ** i) for i in range(253)]
    m = performance_metrics([date(2021, 1, 1) + timedelta(days=i) for i in range(253)], eq,
                            trades=[{"pnl": 10, "return_pct": 0.1}, {"pnl": -5, "return_pct": -0.05}])
    assert m["total_return"] == pytest.approx(1.001 ** 252 - 1, rel=1e-6)
    assert m["max_drawdown"] == 0
    assert m["win_rate"] == 0.5 and m["profit_factor"] == pytest.approx(2.0)
    assert m["sharpe_ratio"] is None  # zero variance -> undefined, never infinity
