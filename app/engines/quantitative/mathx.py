"""Pure-Python numerical primitives used by every FinE AI analytics engine.

Implemented with the standard library only (``math``, ``statistics``) so the
core quantitative, portfolio and risk engines keep working even when NumPy /
SciPy cannot be installed or are blocked on a machine.  Matrices are lists of
row lists; they are small (tens of assets), so O(n^3) routines are fine.
"""
from __future__ import annotations

import math
from statistics import NormalDist
from typing import Callable, Sequence

TRADING_DAYS = 252
_NORMAL = NormalDist()


# ---------------------------------------------------------------- descriptive
def mean(xs: Sequence[float]) -> float:
    if not xs:
        raise ValueError("mean() of an empty sequence")
    return math.fsum(xs) / len(xs)


def variance(xs: Sequence[float], ddof: int = 1) -> float:
    n = len(xs)
    if n - ddof <= 0:
        raise ValueError("not enough observations for variance")
    m = mean(xs)
    return math.fsum((x - m) ** 2 for x in xs) / (n - ddof)


def stdev(xs: Sequence[float], ddof: int = 1) -> float:
    return math.sqrt(variance(xs, ddof))


def covariance(xs: Sequence[float], ys: Sequence[float], ddof: int = 1) -> float:
    if len(xs) != len(ys):
        raise ValueError("covariance() requires equal-length sequences")
    n = len(xs)
    if n - ddof <= 0:
        raise ValueError("not enough observations for covariance")
    mx, my = mean(xs), mean(ys)
    return math.fsum((a - mx) * (b - my) for a, b in zip(xs, ys)) / (n - ddof)


def correlation(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    sx, sy = stdev(xs), stdev(ys)
    if sx == 0 or sy == 0:
        return None
    return covariance(xs, ys) / (sx * sy)


def quantile(xs: Sequence[float], q: float) -> float:
    """Linear-interpolation quantile (identical to NumPy's default method)."""
    if not xs:
        raise ValueError("quantile() of an empty sequence")
    if not 0.0 <= q <= 1.0:
        raise ValueError("q must be within [0, 1]")
    s = sorted(xs)
    if len(s) == 1:
        return s[0]
    pos = (len(s) - 1) * q
    lo, hi = math.floor(pos), math.ceil(pos)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def median(xs: Sequence[float]) -> float:
    return quantile(xs, 0.5)


def mad(xs: Sequence[float]) -> float:
    """Median absolute deviation (unscaled)."""
    m = median(xs)
    return median([abs(x - m) for x in xs])


def robust_z(x: float, history: Sequence[float]) -> float | None:
    """Robust z-score of ``x`` against ``history`` using median / 1.4826*MAD."""
    if len(history) < 3:
        return None
    m = median(history)
    scale = 1.4826 * mad(history)
    if scale <= 1e-12:
        sd = stdev(history) if len(history) > 1 else 0.0
        if sd <= 1e-12:
            return 0.0 if abs(x - m) < 1e-12 else 10.0
        scale = sd
    return (x - m) / scale


def skewness(xs: Sequence[float]) -> float | None:
    n = len(xs)
    if n < 3:
        return None
    m, s = mean(xs), stdev(xs, ddof=0)
    if s == 0:
        return 0.0
    return math.fsum(((x - m) / s) ** 3 for x in xs) / n


def excess_kurtosis(xs: Sequence[float]) -> float | None:
    n = len(xs)
    if n < 4:
        return None
    m, s = mean(xs), stdev(xs, ddof=0)
    if s == 0:
        return 0.0
    return math.fsum(((x - m) / s) ** 4 for x in xs) / n - 3.0


# ------------------------------------------------------------------- returns
def pct_change(values: Sequence[float]) -> list[float]:
    out = []
    for prev, cur in zip(values[:-1], values[1:]):
        out.append(cur / prev - 1.0 if prev else 0.0)
    return out


def log_returns(values: Sequence[float]) -> list[float]:
    out = []
    for prev, cur in zip(values[:-1], values[1:]):
        out.append(math.log(cur / prev) if prev > 0 and cur > 0 else 0.0)
    return out


def cumulative_index(returns: Sequence[float], start: float = 1.0) -> list[float]:
    out = [start]
    for r in returns:
        out.append(out[-1] * (1.0 + r))
    return out


def drawdown_series(equity: Sequence[float]) -> list[float]:
    peak = -math.inf
    out = []
    for v in equity:
        peak = max(peak, v)
        out.append(v / peak - 1.0 if peak > 0 else 0.0)
    return out


def max_drawdown(equity: Sequence[float]) -> dict:
    """Maximum drawdown with peak / trough / recovery indices and duration (bars)."""
    if not equity:
        return {"max_drawdown": 0.0, "peak_index": None, "trough_index": None,
                "recovery_index": None, "duration_bars": 0}
    peak_val, peak_idx = equity[0], 0
    mdd, mdd_peak, mdd_trough = 0.0, 0, 0
    for i, v in enumerate(equity):
        if v > peak_val:
            peak_val, peak_idx = v, i
        dd = v / peak_val - 1.0 if peak_val > 0 else 0.0
        if dd < mdd:
            mdd, mdd_peak, mdd_trough = dd, peak_idx, i
    recovery = None
    if mdd < 0:
        target = equity[mdd_peak]
        for j in range(mdd_trough, len(equity)):
            if equity[j] >= target:
                recovery = j
                break
    end = recovery if recovery is not None else len(equity) - 1
    return {"max_drawdown": mdd, "peak_index": mdd_peak, "trough_index": mdd_trough,
            "recovery_index": recovery, "duration_bars": end - mdd_peak if mdd < 0 else 0}


def downside_deviation(returns: Sequence[float], mar: float = 0.0) -> float:
    if not returns:
        return 0.0
    return math.sqrt(math.fsum(min(0.0, r - mar) ** 2 for r in returns) / len(returns))


def cagr(start_value: float, end_value: float, days: float) -> float | None:
    if start_value <= 0 or end_value <= 0 or days <= 0:
        return None
    return (end_value / start_value) ** (365.25 / days) - 1.0


def ewma_volatility(returns: Sequence[float], lam: float = 0.94) -> list[float]:
    """RiskMetrics EWMA volatility; element i is the forecast made after return i."""
    if not returns:
        return []
    seed = returns[: min(20, len(returns))]
    var = variance(seed, ddof=0) if len(seed) > 1 else returns[0] ** 2
    out = []
    for r in returns:
        var = lam * var + (1.0 - lam) * r * r
        out.append(math.sqrt(var))
    return out


# --------------------------------------------------------------- distribution
def norm_ppf(p: float) -> float:
    return _NORMAL.inv_cdf(p)


def norm_cdf(x: float) -> float:
    return _NORMAL.cdf(x)


def norm_pdf(x: float) -> float:
    return _NORMAL.pdf(x)


# ------------------------------------------------------------- linear algebra
def zeros(n: int, m: int) -> list[list[float]]:
    return [[0.0] * m for _ in range(n)]


def identity(n: int) -> list[list[float]]:
    return [[1.0 if i == j else 0.0 for j in range(n)] for i in range(n)]


def transpose(a: Sequence[Sequence[float]]) -> list[list[float]]:
    return [list(col) for col in zip(*a)]


def dot(a: Sequence[float], b: Sequence[float]) -> float:
    return math.fsum(x * y for x, y in zip(a, b))


def matvec(a: Sequence[Sequence[float]], v: Sequence[float]) -> list[float]:
    return [dot(row, v) for row in a]


def matmul(a: Sequence[Sequence[float]], b: Sequence[Sequence[float]]) -> list[list[float]]:
    bt = transpose(b)
    return [[dot(row, col) for col in bt] for row in a]


def quad_form(w: Sequence[float], cov: Sequence[Sequence[float]]) -> float:
    return dot(w, matvec(cov, w))


def cholesky(a: Sequence[Sequence[float]]) -> list[list[float]]:
    """Lower-triangular Cholesky factor; adds diagonal jitter if needed (PSD input)."""
    n = len(a)
    trace = sum(a[i][i] for i in range(n)) / max(n, 1)
    for jitter in (0.0, 1e-12, 1e-10, 1e-8, 1e-6):
        lower = zeros(n, n)
        ok = True
        for i in range(n):
            for j in range(i + 1):
                s = math.fsum(lower[i][k] * lower[j][k] for k in range(j))
                if i == j:
                    val = a[i][i] + jitter * max(trace, 1e-12) - s
                    if val <= 0:
                        ok = False
                        break
                    lower[i][j] = math.sqrt(val)
                else:
                    lower[i][j] = (a[i][j] - s) / lower[j][j]
            if not ok:
                break
        if ok:
            return lower
    raise ValueError("matrix is not positive semi-definite")


def solve(a: Sequence[Sequence[float]], b: Sequence[float]) -> list[float]:
    """Solve A x = b with Gaussian elimination and partial pivoting."""
    n = len(a)
    m = [list(map(float, row)) + [float(b[i])] for i, row in enumerate(a)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(m[r][col]))
        if abs(m[pivot][col]) < 1e-14:
            raise ValueError("singular matrix")
        m[col], m[pivot] = m[pivot], m[col]
        for r in range(col + 1, n):
            f = m[r][col] / m[col][col]
            if f:
                for c in range(col, n + 1):
                    m[r][c] -= f * m[col][c]
    x = [0.0] * n
    for r in range(n - 1, -1, -1):
        x[r] = (m[r][n] - math.fsum(m[r][c] * x[c] for c in range(r + 1, n))) / m[r][r]
    return x


def covariance_matrix(series: Sequence[Sequence[float]], ddof: int = 1) -> list[list[float]]:
    k = len(series)
    means = [mean(s) for s in series]
    n = len(series[0]) if k else 0
    out = zeros(k, k)
    for i in range(k):
        for j in range(i, k):
            c = math.fsum((series[i][t] - means[i]) * (series[j][t] - means[j]) for t in range(n)) / (n - ddof)
            out[i][j] = out[j][i] = c
    return out


def correlation_matrix(series: Sequence[Sequence[float]]) -> list[list[float]]:
    cov = covariance_matrix(series)
    k = len(cov)
    sd = [math.sqrt(max(cov[i][i], 0.0)) for i in range(k)]
    return [[(cov[i][j] / (sd[i] * sd[j])) if sd[i] > 0 and sd[j] > 0 else (1.0 if i == j else 0.0)
             for j in range(k)] for i in range(k)]


def ols(x_rows: Sequence[Sequence[float]], y: Sequence[float], ridge: float = 0.0,
        add_intercept: bool = True) -> dict:
    """Ordinary least squares / ridge via normal equations (intercept not penalised)."""
    rows = [([1.0] if add_intercept else []) + list(r) for r in x_rows]
    p = len(rows[0])
    xtx = zeros(p, p)
    xty = [0.0] * p
    for r, yi in zip(rows, y):
        for i in range(p):
            xty[i] += r[i] * yi
            ri = r[i]
            for j in range(i, p):
                xtx[i][j] += ri * r[j]
    for i in range(p):
        for j in range(i):
            xtx[i][j] = xtx[j][i]
    start = 1 if add_intercept else 0
    for i in range(start, p):
        xtx[i][i] += ridge
    beta = solve(xtx, xty)
    fitted = [dot(r, beta) for r in rows]
    resid = [yi - fi for yi, fi in zip(y, fitted)]
    ybar = mean(y)
    ss_tot = math.fsum((yi - ybar) ** 2 for yi in y)
    ss_res = math.fsum(e * e for e in resid)
    return {
        "intercept": beta[0] if add_intercept else 0.0,
        "coef": beta[start:],
        "r2": 1.0 - ss_res / ss_tot if ss_tot > 0 else 0.0,
        "residuals": resid,
    }


# --------------------------------------------------------------------- utils
def rolling_apply(xs: Sequence[float], window: int, fn: Callable[[Sequence[float]], float]) -> list:
    out: list = [None] * len(xs)
    for i in range(window - 1, len(xs)):
        out[i] = fn(xs[i - window + 1: i + 1])
    return out


def rank_percentile(values: Sequence[float]) -> list[float]:
    """Average-rank percentile in [0, 1] for each value."""
    n = len(values)
    if n == 0:
        return []
    if n == 1:
        return [0.5]
    order = sorted(range(n), key=lambda i: values[i])
    ranks = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j + 1 < n and values[order[j + 1]] == values[order[i]]:
            j += 1
        avg = (i + j) / 2.0
        for k in range(i, j + 1):
            ranks[order[k]] = avg / (n - 1)
        i = j + 1
    return ranks


def clip(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def safe_div(a: float, b: float, default=None):
    return a / b if b not in (0, 0.0) and b is not None else default


def round_or_none(x, ndigits: int = 6):
    if x is None:
        return None
    if isinstance(x, float) and (math.isnan(x) or math.isinf(x)):
        return None
    return round(x, ndigits)
