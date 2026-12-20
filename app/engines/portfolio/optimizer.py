"""Constrained long-only portfolio optimisation (pure Python).

All optimisers work on annualised inputs: ``mu`` (historical mean returns x 252)
and ``cov`` (sample covariance x 252, optionally shrunk toward its diagonal).
Constraints: sum(w) = 1 and per-asset bounds lo <= w_i <= hi.  Problems are
solved with projected gradient methods; the projection onto the bounded
simplex is exact (bisection on the Lagrange multiplier).

IMPORTANT: historical sample means are extremely noisy estimates of future
returns.  Max-Sharpe and frontier results are illustrative, not forecasts.
"""
from __future__ import annotations

import math
from typing import Sequence

from ..quantitative.mathx import dot, matvec, mean, quad_form, round_or_none

METHODS = ("equal_weight", "inverse_volatility", "min_variance", "max_sharpe", "risk_parity")


class OptimizationError(ValueError):
    pass


def project_bounded_simplex(v: Sequence[float], lo: Sequence[float], hi: Sequence[float], total: float = 1.0) -> list[float]:
    """Euclidean projection of ``v`` onto {w : sum w = total, lo <= w <= hi}."""
    if sum(lo) - total > 1e-9 or total - sum(hi) > 1e-9:
        raise OptimizationError("Weight bounds are infeasible: check minimum/maximum weights.")
    a = min(v[i] - hi[i] for i in range(len(v))) - 1.0
    b = max(v[i] - lo[i] for i in range(len(v))) + 1.0
    for _ in range(200):
        tau = (a + b) / 2.0
        s = sum(min(hi[i], max(lo[i], v[i] - tau)) for i in range(len(v)))
        if s > total:
            a = tau
        else:
            b = tau
    tau = (a + b) / 2.0
    w = [min(hi[i], max(lo[i], v[i] - tau)) for i in range(len(v))]
    drift = total - sum(w)  # distribute residual rounding into a free coordinate
    if abs(drift) > 1e-12:
        for i in range(len(w)):
            room = (hi[i] - w[i]) if drift > 0 else (w[i] - lo[i])
            if room > abs(drift):
                w[i] += drift
                break
    return w


def _lambda_max(cov: Sequence[Sequence[float]]) -> float:
    n = len(cov)
    v = [1.0 / math.sqrt(n)] * n
    lam = 0.0
    for _ in range(100):
        w = matvec(cov, v)
        norm = math.sqrt(dot(w, w))
        if norm == 0:
            return 1e-12
        v = [x / norm for x in w]
        lam = norm
    return lam


def _pgd(grad, w0, lo, hi, step, iters=4000, tol=1e-10):
    w = project_bounded_simplex(w0, lo, hi)
    for _ in range(iters):
        g = grad(w)
        nw = project_bounded_simplex([w[i] - step * g[i] for i in range(len(w))], lo, hi)
        if max(abs(nw[i] - w[i]) for i in range(len(w))) < tol:
            return nw
        w = nw
    return w


def portfolio_stats(w: Sequence[float], mu: Sequence[float], cov: Sequence[Sequence[float]], rf: float = 0.0) -> dict:
    ret = dot(w, mu)
    var = max(quad_form(w, cov), 0.0)
    vol = math.sqrt(var)
    mrc = matvec(cov, w)
    rc = [w[i] * mrc[i] for i in range(len(w))]
    return {
        "expected_return": ret, "volatility": vol,
        "sharpe": (ret - rf) / vol if vol > 0 else None,
        "risk_contributions": [(c / var) if var > 0 else 0.0 for c in rc],
    }


def min_variance(cov, lo, hi):
    n = len(cov)
    step = 1.0 / (2.0 * _lambda_max(cov))
    return _pgd(lambda w: [2.0 * g for g in matvec(cov, w)], [1.0 / n] * n, lo, hi, step)


def mean_variance(mu, cov, gamma, lo, hi, w0=None):
    """argmax mu'w - gamma/2 * w'Cov w subject to the constraints."""
    n = len(cov)
    step = 1.0 / (gamma * _lambda_max(cov) + 1e-12)
    return _pgd(lambda w: [gamma * g - m for g, m in zip(matvec(cov, w), mu)], w0 or [1.0 / n] * n, lo, hi, step)


def efficient_frontier(mu, cov, lo, hi, points: int = 30) -> list[dict]:
    """Trace the long-only frontier by sweeping the risk-aversion coefficient."""
    frontier, seen = [], set()
    w_prev = None
    for k in range(points):
        gamma = 10 ** (3.0 - 4.5 * k / max(points - 1, 1))  # 1000 -> ~0.03
        w = mean_variance(mu, cov, gamma, lo, hi, w_prev)
        w_prev = w
        st = portfolio_stats(w, mu, cov)
        key = (round(st["volatility"], 5), round(st["expected_return"], 5))
        if key in seen:
            continue
        seen.add(key)
        frontier.append({"volatility": st["volatility"], "expected_return": st["expected_return"], "weights": w})
    frontier.sort(key=lambda p: p["volatility"])
    return frontier


def max_sharpe(mu, cov, rf, lo, hi, frontier=None):
    frontier = frontier or efficient_frontier(mu, cov, lo, hi)
    best = max(frontier, key=lambda p: (p["expected_return"] - rf) / p["volatility"] if p["volatility"] > 0 else -1e9)
    w = best["weights"]

    def sharpe(x):
        st = portfolio_stats(x, mu, cov, rf)
        return st["sharpe"] if st["sharpe"] is not None else -1e9

    best_s, step = sharpe(w), 0.05
    for _ in range(400):  # projected gradient ascent refinement on the Sharpe ratio
        vol = math.sqrt(max(quad_form(w, cov), 1e-18))
        ex = dot(w, mu) - rf
        cw = matvec(cov, w)
        g = [(mu[i] * vol - ex * cw[i] / vol) / (vol * vol) for i in range(len(w))]
        cand = project_bounded_simplex([w[i] + step * g[i] for i in range(len(w))], lo, hi)
        s = sharpe(cand)
        if s > best_s + 1e-12:
            w, best_s = cand, s
        else:
            step *= 0.5
            if step < 1e-6:
                break
    return w


def risk_parity(cov, lo, hi, iters: int = 2000):
    n = len(cov)
    vols = [math.sqrt(max(cov[i][i], 1e-18)) for i in range(n)]
    w = project_bounded_simplex([(1.0 / v) / sum(1.0 / x for x in vols) for v in vols], lo, hi)
    for _ in range(iters):
        mrc = matvec(cov, w)
        var = dot(w, mrc)
        target = var / n
        nw = [w[i] * math.sqrt(target / (w[i] * mrc[i])) if w[i] * mrc[i] > 0 else w[i] for i in range(n)]
        s = sum(nw)
        nw = project_bounded_simplex([x / s for x in nw], lo, hi)
        if max(abs(nw[i] - w[i]) for i in range(n)) < 1e-10:
            return nw
        w = nw
    return w


def inverse_volatility(cov, lo, hi):
    inv = [1.0 / math.sqrt(max(cov[i][i], 1e-18)) for i in range(len(cov))]
    s = sum(inv)
    return project_bounded_simplex([x / s for x in inv], lo, hi)


def shrink_covariance(cov, delta: float):
    if delta <= 0:
        return cov
    n = len(cov)
    return [[cov[i][j] * (1.0 - delta) + (cov[i][j] * delta if i == j else 0.0) for j in range(n)] for i in range(n)]


def optimize(symbols: Sequence[str], returns: Sequence[Sequence[float]], method: str, min_weight: float = 0.0,
             max_weight: float = 1.0, risk_free: float = 0.0, shrinkage: float = 0.1, periods: int = 252,
             frontier_points: int = 30) -> dict:
    """Run an allocation method on aligned daily returns (one list per symbol)."""
    n = len(symbols)
    if method not in METHODS:
        raise OptimizationError(f"Unknown method '{method}'. Choose from {', '.join(METHODS)}.")
    if n < 2:
        raise OptimizationError("Select at least two assets.")
    t = len(returns[0])
    if t < 60:
        raise OptimizationError(f"At least 60 overlapping daily observations are required (got {t}).")
    if not 0 <= min_weight < 1 or not 0 < max_weight <= 1 or min_weight > max_weight:
        raise OptimizationError("Weight bounds must satisfy 0 <= min <= max <= 1.")
    if n * max_weight < 1 - 1e-9:
        raise OptimizationError(f"Infeasible: {n} assets x max weight {max_weight:.0%} < 100%.")
    if n * min_weight > 1 + 1e-9:
        raise OptimizationError(f"Infeasible: {n} assets x min weight {min_weight:.0%} > 100%.")
    lo, hi = [min_weight] * n, [max_weight] * n
    mu = [mean(r) * periods for r in returns]
    means = [mean(r) for r in returns]
    cov = [[sum((returns[i][k] - means[i]) * (returns[j][k] - means[j]) for k in range(t)) / (t - 1) * periods
            for j in range(n)] for i in range(n)]
    cov = shrink_covariance(cov, shrinkage)

    frontier = efficient_frontier(mu, cov, lo, hi, frontier_points)
    if method == "equal_weight":
        w = project_bounded_simplex([1.0 / n] * n, lo, hi)
    elif method == "inverse_volatility":
        w = inverse_volatility(cov, lo, hi)
    elif method == "min_variance":
        w = min_variance(cov, lo, hi)
    elif method == "max_sharpe":
        w = max_sharpe(mu, cov, risk_free, lo, hi, frontier)
    else:
        w = risk_parity(cov, lo, hi)
    st = portfolio_stats(w, mu, cov, risk_free)
    asset_stats = [{"symbol": s, "expected_return": round_or_none(mu[i]), "volatility": round_or_none(math.sqrt(cov[i][i])),
                    "weight": round_or_none(w[i]), "risk_contribution": round_or_none(st["risk_contributions"][i])}
                   for i, s in enumerate(symbols)]
    return {
        "method": method,
        "weights": {s: round(w[i], 6) for i, s in enumerate(symbols)},
        "expected_return": round_or_none(st["expected_return"]),
        "volatility": round_or_none(st["volatility"]),
        "sharpe": round_or_none(st["sharpe"], 4),
        "assets": asset_stats,
        "frontier": [{"volatility": round_or_none(p["volatility"]), "expected_return": round_or_none(p["expected_return"]),
                      "sharpe": round_or_none((p["expected_return"] - risk_free) / p["volatility"], 4) if p["volatility"] else None}
                     for p in frontier],
        "observations": t,
        "assumptions": [
            f"Expected returns are historical sample means over {t} daily observations, annualised x{periods}; "
            "they are noisy estimates, not forecasts.",
            f"Covariance: sample covariance annualised x{periods}, shrunk {shrinkage:.0%} toward its diagonal.",
            f"Constraints: long-only, fully invested, {min_weight:.0%} <= weight <= {max_weight:.0%} per asset.",
            f"Risk-free rate used for Sharpe ratios: {risk_free:.2%} (annual).",
            "Optimisation uses projected-gradient numerical methods; results are approximate optima.",
            "No transaction costs, taxes or liquidity constraints are considered.",
        ],
    }
