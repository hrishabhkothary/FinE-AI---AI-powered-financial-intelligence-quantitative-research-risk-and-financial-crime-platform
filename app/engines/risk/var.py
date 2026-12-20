"""Market-risk measures: VaR, Expected Shortfall, volatility, beta, risk contributions.

Conventions: VaR and ES are returned as POSITIVE loss fractions of portfolio
value (e.g. 0.023 = 2.3%).  ``confidence`` is e.g. 0.95 or 0.99.  Horizon
scaling for historical/parametric measures uses the square-root-of-time rule
(assumes i.i.d. returns - disclosed in every report).
"""
from __future__ import annotations

import math
import random
from typing import Sequence

from ..quantitative.mathx import (
    TRADING_DAYS, cholesky, covariance, dot, downside_deviation, matvec, max_drawdown, mean,
    norm_pdf, norm_ppf, quantile, round_or_none, stdev, variance,
)


class RiskError(ValueError):
    pass


def _check(returns: Sequence[float], confidence: float, minimum: int = 30) -> None:
    if len(returns) < minimum:
        raise RiskError(f"At least {minimum} return observations are required (got {len(returns)}).")
    if not 0.5 < confidence < 1.0:
        raise RiskError("confidence must be between 0.5 and 1.0 (e.g. 0.95)")


def historical_var_es(returns: Sequence[float], confidence: float = 0.95, horizon: int = 1) -> dict:
    _check(returns, confidence)
    q = quantile(returns, 1.0 - confidence)
    tail = [r for r in returns if r <= q]
    scale = math.sqrt(horizon)
    return {"var": max(0.0, -q) * scale, "es": max(0.0, -mean(tail)) * scale if tail else max(0.0, -q) * scale}


def parametric_var_es(mu: float, sigma: float, confidence: float = 0.95, horizon: int = 1) -> dict:
    """Gaussian (variance-covariance) VaR / ES for daily mean ``mu`` and stdev ``sigma``."""
    z = norm_ppf(confidence)
    m, s = mu * horizon, sigma * math.sqrt(horizon)
    var = -(m - z * s)
    es = -(m - s * norm_pdf(z) / (1.0 - confidence))
    return {"var": max(0.0, var), "es": max(0.0, es)}


def monte_carlo_var_es(mu: Sequence[float], cov: Sequence[Sequence[float]], weights: Sequence[float],
                       confidence: float = 0.95, horizon: int = 1, sims: int = 10_000, seed: int = 7,
                       bins: int = 40) -> dict:
    """Correlated multivariate-normal simulation of ``horizon``-day portfolio returns."""
    if not 1000 <= sims <= 200_000:
        raise RiskError("Monte Carlo simulations must be between 1,000 and 200,000.")
    rng = random.Random(seed)
    lower = cholesky(cov)
    n = len(weights)
    sq = math.sqrt(horizon)
    port_mu = dot(weights, mu) * horizon
    wl = [sum(weights[i] * lower[i][k] for i in range(n)) for k in range(n)]  # w' L
    outcomes = []
    for _ in range(sims):
        z = [rng.gauss(0.0, 1.0) for _ in range(n)]
        outcomes.append(port_mu + sq * dot(wl, z))
    q = quantile(outcomes, 1.0 - confidence)
    tail = [x for x in outcomes if x <= q]
    lo, hi = min(outcomes), max(outcomes)
    width = (hi - lo) / bins if hi > lo else 1.0
    hist = [0] * bins
    for x in outcomes:
        hist[min(bins - 1, int((x - lo) / width))] += 1
    return {"var": max(0.0, -q), "es": max(0.0, -mean(tail)), "simulations": sims, "seed": seed,
            "histogram": {"edges": [round(lo + k * width, 6) for k in range(bins + 1)], "counts": hist}}


def bootstrap_var_es(port_returns: Sequence[float], confidence: float = 0.95, horizon: int = 1,
                     sims: int = 10_000, seed: int = 11) -> dict:
    """Historical bootstrap: resample daily portfolio returns and compound over the horizon."""
    _check(port_returns, confidence)
    rng = random.Random(seed)
    outcomes = []
    for _ in range(sims):
        g = 1.0
        for _ in range(horizon):
            g *= 1.0 + port_returns[rng.randrange(len(port_returns))]
        outcomes.append(g - 1.0)
    q = quantile(outcomes, 1.0 - confidence)
    tail = [x for x in outcomes if x <= q]
    return {"var": max(0.0, -q), "es": max(0.0, -mean(tail)), "simulations": sims, "seed": seed}


def beta(asset_returns: Sequence[float], market_returns: Sequence[float]) -> float | None:
    if len(asset_returns) < 20 or len(asset_returns) != len(market_returns):
        return None
    vm = variance(market_returns)
    return covariance(asset_returns, market_returns) / vm if vm > 0 else None


def risk_contributions(weights: Sequence[float], cov: Sequence[Sequence[float]], labels: Sequence[str],
                       confidence: float = 0.95, value: float = 1.0) -> list[dict]:
    """Euler decomposition of portfolio volatility (and parametric component VaR)."""
    mrc = matvec(cov, weights)
    var_p = dot(weights, mrc)
    vol = math.sqrt(max(var_p, 0.0))
    z = norm_ppf(confidence)
    out = []
    for i, lab in enumerate(labels):
        comp = weights[i] * mrc[i] / vol if vol > 0 else 0.0
        out.append({
            "symbol": lab, "weight": round_or_none(weights[i]),
            "marginal_contribution": round_or_none(mrc[i] / vol if vol > 0 else 0.0),
            "component_volatility": round_or_none(comp),
            "pct_of_risk": round_or_none(comp / vol if vol > 0 else 0.0),
            "component_var": round_or_none(comp * z * value, 2),
        })
    return sorted(out, key=lambda r: -(r["pct_of_risk"] or 0))


def risk_summary(port_returns: Sequence[float], confidence: float, horizon: int, value: float,
                 periods: int = TRADING_DAYS) -> dict:
    """Headline statistics of a daily portfolio return series."""
    _check(port_returns, confidence)
    mu, sd = mean(port_returns), stdev(port_returns)
    eq = [1.0]
    for r in port_returns:
        eq.append(eq[-1] * (1 + r))
    hist = historical_var_es(port_returns, confidence, horizon)
    para = parametric_var_es(mu, sd, confidence, horizon)
    boot = bootstrap_var_es(port_returns, confidence, horizon)
    return {
        "observations": len(port_returns),
        "daily_mean": round_or_none(mu, 8), "daily_volatility": round_or_none(sd, 8),
        "annualized_volatility": round_or_none(sd * math.sqrt(periods)),
        "downside_deviation_annualized": round_or_none(downside_deviation(port_returns) * math.sqrt(periods)),
        "max_drawdown": round_or_none(max_drawdown(eq)["max_drawdown"]),
        "historical_var": round_or_none(hist["var"]), "historical_es": round_or_none(hist["es"]),
        "parametric_var": round_or_none(para["var"]), "parametric_es": round_or_none(para["es"]),
        "bootstrap_var": round_or_none(boot["var"]), "bootstrap_es": round_or_none(boot["es"]),
        "historical_var_amount": round_or_none(hist["var"] * value, 2),
        "historical_es_amount": round_or_none(hist["es"] * value, 2),
        "parametric_var_amount": round_or_none(para["var"] * value, 2),
        "parametric_es_amount": round_or_none(para["es"] * value, 2),
        "bootstrap_var_amount": round_or_none(boot["var"] * value, 2),
        "bootstrap_es_amount": round_or_none(boot["es"] * value, 2),
        "worst_day": round_or_none(min(port_returns)), "best_day": round_or_none(max(port_returns)),
    }


def var_backtest(port_returns: Sequence[float], confidence: float = 0.95, window: int = 250) -> dict:
    """Rolling historical-VaR exception count (Basel 'traffic light' style check)."""
    if len(port_returns) <= window + 20:
        return {"available": False, "reason": f"needs more than {window + 20} observations"}
    exceptions, tests = 0, 0
    for t in range(window, len(port_returns)):
        v = -quantile(port_returns[t - window:t], 1.0 - confidence)
        tests += 1
        if -port_returns[t] > v:
            exceptions += 1
    expected = tests * (1.0 - confidence)
    return {"available": True, "tests": tests, "exceptions": exceptions, "expected": round(expected, 1),
            "exception_rate": round(exceptions / tests, 4), "window": window}
