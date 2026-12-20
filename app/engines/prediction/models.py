"""Model backends.

* Pure-Python models (always available): ridge regression, L2 logistic
  regression (Newton/IRLS), k-means, robust z-score anomaly detector.
* scikit-learn models (optional, imported lazily): Ridge, LogisticRegression,
  RandomForest, HistGradientBoosting, IsolationForest, KMeans.

If scikit-learn cannot be imported (not installed, or blocked by OS policy)
the service layer reports *why* and offers the pure-Python algorithms instead.
"""
from __future__ import annotations

import math
import random
from typing import Sequence

from ..quantitative.mathx import mad, median, solve, stdev

ALGORITHMS = {
    "regression": {
        "ridge": {"label": "Ridge regression", "requires_sklearn": False},
        "random_forest": {"label": "Random forest regressor", "requires_sklearn": True},
        "gradient_boosting": {"label": "Histogram gradient boosting regressor", "requires_sklearn": True},
    },
    "classification": {
        "logistic": {"label": "L2 logistic regression", "requires_sklearn": False},
        "random_forest": {"label": "Random forest classifier", "requires_sklearn": True},
        "gradient_boosting": {"label": "Histogram gradient boosting classifier", "requires_sklearn": True},
    },
    "anomaly": {
        "robust_z": {"label": "Robust z-score (median/MAD)", "requires_sklearn": False},
        "isolation_forest": {"label": "Isolation Forest", "requires_sklearn": True},
    },
    "clustering": {"kmeans": {"label": "k-means clustering", "requires_sklearn": False}},
}


class ModelUnavailable(RuntimeError):
    pass


_SK_STATUS: dict | None = None


def sklearn_status() -> dict:
    """Probe scikit-learn once per process; never raises."""
    global _SK_STATUS
    if _SK_STATUS is None:
        try:
            import numpy  # noqa: F401
            import sklearn

            _SK_STATUS = {"available": True, "version": sklearn.__version__, "numpy": numpy.__version__}
        except Exception as exc:  # ImportError, OSError (blocked DLL), ...
            _SK_STATUS = {"available": False, "error": f"{type(exc).__name__}: {exc}"}
    return _SK_STATUS


def _sigmoid(z: float) -> float:
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)


class Scaler:
    def fit(self, x: Sequence[Sequence[float]]):
        p = len(x[0])
        n = len(x)
        self.means = [sum(r[j] for r in x) / n for j in range(p)]
        self.sds = []
        for j in range(p):
            v = sum((r[j] - self.means[j]) ** 2 for r in x) / max(n - 1, 1)
            self.sds.append(math.sqrt(v) or 1.0)
        return self

    def transform(self, x):
        return [[(r[j] - self.means[j]) / self.sds[j] for j in range(len(self.means))] for r in x]


class PureRidge:
    backend = "pure-python"

    def __init__(self, alpha: float = 1.0):
        self.alpha = alpha

    def fit(self, x, y):
        self.scaler = Scaler().fit(x)
        xs = self.scaler.transform(x)
        p = len(xs[0])
        rows = [[1.0] + r for r in xs]
        xtx = [[0.0] * (p + 1) for _ in range(p + 1)]
        xty = [0.0] * (p + 1)
        for r, yi in zip(rows, y):
            for i in range(p + 1):
                xty[i] += r[i] * yi
                for j in range(i, p + 1):
                    xtx[i][j] += r[i] * r[j]
        for i in range(p + 1):
            for j in range(i):
                xtx[i][j] = xtx[j][i]
            if i > 0:
                xtx[i][i] += self.alpha
        beta = solve(xtx, xty)
        self.intercept, self.coef = beta[0], beta[1:]
        return self

    def predict(self, x):
        return [self.intercept + sum(c * v for c, v in zip(self.coef, r)) for r in self.scaler.transform(x)]

    def importances(self):
        return [abs(c) for c in self.coef]

    def state(self):
        return {"type": "PureRidge", "alpha": self.alpha, "intercept": self.intercept, "coef": self.coef,
                "means": self.scaler.means, "sds": self.scaler.sds}


class PureLogistic:
    backend = "pure-python"

    def __init__(self, l2: float = 1.0, max_iter: int = 60, class_weight: str | None = None):
        self.l2, self.max_iter, self.class_weight = l2, max_iter, class_weight

    def fit(self, x, y):
        self.scaler = Scaler().fit(x)
        xs = [[1.0] + r for r in self.scaler.transform(x)]
        n, p = len(xs), len(xs[0])
        pos = sum(y)
        if pos == 0 or pos == n:
            raise ValueError("training labels contain a single class")
        if self.class_weight == "balanced":
            w_pos, w_neg = n / (2.0 * pos), n / (2.0 * (n - pos))
        else:
            w_pos = w_neg = 1.0
        beta = [0.0] * p
        for _ in range(self.max_iter):
            grad = [0.0] * p
            hess = [[0.0] * p for _ in range(p)]
            for r, yi in zip(xs, y):
                z = sum(b * v for b, v in zip(beta, r))
                pr = _sigmoid(z)
                sw = w_pos if yi else w_neg
                g = sw * (yi - pr)
                h = sw * pr * (1.0 - pr)
                for i in range(p):
                    grad[i] += g * r[i]
                    hri = h * r[i]
                    for j in range(i, p):
                        hess[i][j] += hri * r[j]
            for i in range(p):
                for j in range(i):
                    hess[i][j] = hess[j][i]
                if i > 0:
                    grad[i] -= self.l2 * beta[i]
                    hess[i][i] += self.l2
                hess[i][i] += 1e-9
            step = solve(hess, grad)
            beta = [b + s for b, s in zip(beta, step)]
            if max(abs(s) for s in step) < 1e-7:
                break
        self.intercept, self.coef = beta[0], beta[1:]
        return self

    def predict_proba(self, x):
        return [_sigmoid(self.intercept + sum(c * v for c, v in zip(self.coef, r))) for r in self.scaler.transform(x)]

    def importances(self):
        return [abs(c) for c in self.coef]

    def state(self):
        return {"type": "PureLogistic", "l2": self.l2, "intercept": self.intercept, "coef": self.coef,
                "means": self.scaler.means, "sds": self.scaler.sds}


class PureKMeans:
    backend = "pure-python"

    def __init__(self, k: int = 3, n_init: int = 5, max_iter: int = 100, seed: int = 42):
        self.k, self.n_init, self.max_iter, self.seed = k, n_init, max_iter, seed

    @staticmethod
    def _d2(a, b):
        return sum((x - y) ** 2 for x, y in zip(a, b))

    def fit(self, x):
        if len(x) < self.k:
            raise ValueError("fewer observations than clusters")
        rng = random.Random(self.seed)
        best = None
        for _ in range(self.n_init):
            centers = [list(x[rng.randrange(len(x))])]
            while len(centers) < self.k:  # k-means++ seeding
                d = [min(self._d2(p, c) for c in centers) for p in x]
                tot = sum(d)
                r = rng.random() * tot if tot > 0 else 0.0
                acc = 0.0
                for p, di in zip(x, d):
                    acc += di
                    if acc >= r:
                        centers.append(list(p))
                        break
                else:
                    centers.append(list(x[rng.randrange(len(x))]))
            labels = [0] * len(x)
            for _ in range(self.max_iter):
                labels = [min(range(self.k), key=lambda c: self._d2(p, centers[c])) for p in x]
                new = []
                for c in range(self.k):
                    members = [p for p, lab in zip(x, labels) if lab == c]
                    new.append([sum(col) / len(members) for col in zip(*members)] if members else centers[c])
                if new == centers:
                    break
                centers = new
            inertia = sum(self._d2(p, centers[lab]) for p, lab in zip(x, labels))
            if best is None or inertia < best[0]:
                best = (inertia, centers, labels)
        self.inertia, self.centers, self.labels = best
        return self

    def predict(self, x):
        return [min(range(self.k), key=lambda c: self._d2(p, self.centers[c])) for p in x]


class RobustZAnomaly:
    backend = "pure-python"

    def fit(self, x):
        cols = list(zip(*x))
        self.center = [median(c) for c in cols]
        self.scale = []
        for c in cols:
            s = 1.4826 * mad(c)
            if s <= 1e-12:
                s = stdev(c) if len(c) > 1 else 1.0
            self.scale.append(s or 1.0)
        return self

    def score(self, x):
        """Higher = more anomalous: root-mean-square of capped robust z-scores."""
        out = []
        for r in x:
            zs = [min(abs((v - m) / s), 12.0) for v, m, s in zip(r, self.center, self.scale)]
            out.append(math.sqrt(sum(z * z for z in zs) / len(zs)))
        return out


class SklearnModel:
    backend = "scikit-learn"

    def __init__(self, kind: str, algorithm: str, params: dict | None = None, seed: int = 42):
        status = sklearn_status()
        if not status["available"]:
            raise ModelUnavailable("scikit-learn is not available: " + status.get("error", "unknown error"))
        self.kind, self.algorithm, self.params, self.seed = kind, algorithm, params or {}, seed
        self.est = self._build()

    def _build(self):
        from sklearn import ensemble, linear_model, preprocessing, pipeline, cluster

        p, s = self.params, self.seed
        cw = p.get("class_weight", "balanced")
        if self.kind == "regression":
            if self.algorithm == "ridge":
                return pipeline.make_pipeline(preprocessing.StandardScaler(), linear_model.Ridge(alpha=p.get("alpha", 1.0)))
            if self.algorithm == "random_forest":
                return ensemble.RandomForestRegressor(n_estimators=p.get("n_estimators", 200), max_depth=p.get("max_depth", 6),
                                                      min_samples_leaf=p.get("min_samples_leaf", 20), n_jobs=1, random_state=s)
            if self.algorithm == "gradient_boosting":
                return ensemble.HistGradientBoostingRegressor(max_iter=p.get("max_iter", 200), learning_rate=p.get("learning_rate", 0.05),
                                                              max_depth=p.get("max_depth", 4), l2_regularization=1.0,
                                                              early_stopping=False, random_state=s)
        if self.kind == "classification":
            if self.algorithm == "logistic":
                reg = 1.0 / p.get("C", 1.0)
                lr_kw = ({"alpha": reg} if "alpha" in linear_model.LogisticRegression().get_params() else {"C": 1.0 / reg})
                return pipeline.make_pipeline(preprocessing.StandardScaler(),
                                              linear_model.LogisticRegression(max_iter=2000, class_weight=cw, **lr_kw))
            if self.algorithm == "random_forest":
                return ensemble.RandomForestClassifier(n_estimators=p.get("n_estimators", 200), max_depth=p.get("max_depth", 8),
                                                       min_samples_leaf=p.get("min_samples_leaf", 10),
                                                       class_weight="balanced_subsample" if cw else None, n_jobs=1, random_state=s)
            if self.algorithm == "gradient_boosting":
                return ensemble.HistGradientBoostingClassifier(max_iter=p.get("max_iter", 200), learning_rate=p.get("learning_rate", 0.05),
                                                               max_depth=p.get("max_depth", 6), class_weight=cw,
                                                               early_stopping=False, random_state=s)
        if self.kind == "anomaly" and self.algorithm == "isolation_forest":
            return ensemble.IsolationForest(n_estimators=p.get("n_estimators", 200), contamination="auto", random_state=s, n_jobs=1)
        if self.kind == "clustering" and self.algorithm == "kmeans":
            return cluster.KMeans(n_clusters=p.get("k", 3), n_init=10, random_state=s)
        raise ModelUnavailable(f"Unsupported scikit-learn model {self.kind}/{self.algorithm}")

    @staticmethod
    def _arr(x):
        import numpy as np

        return x if isinstance(x, np.ndarray) else np.asarray(x, dtype=float)

    def fit(self, x, y=None):
        self.est.fit(self._arr(x), None if y is None else self._arr(y))
        return self

    def predict(self, x):
        return [float(v) for v in self.est.predict(self._arr(x))]

    def predict_proba(self, x):
        return [float(v) for v in self.est.predict_proba(self._arr(x))[:, 1]]

    def score(self, x):  # anomaly: higher = more anomalous
        return [float(-v) for v in self.est.score_samples(self._arr(x))]

    def importances(self):
        est = self.est
        if hasattr(est, "steps"):
            est = est.steps[-1][1]
        if hasattr(est, "feature_importances_"):
            return [float(v) for v in est.feature_importances_]
        if hasattr(est, "coef_"):
            coef = est.coef_
            coef = coef[0] if getattr(coef, "ndim", 1) > 1 else coef
            return [abs(float(v)) for v in coef]
        return None


def make_model(kind: str, algorithm: str, params: dict | None = None, seed: int = 42):
    """Instantiate a model. Pure-Python implementations are used for linear models,
    k-means and robust-z when scikit-learn is unavailable."""
    spec = ALGORITHMS.get(kind, {}).get(algorithm)
    if spec is None:
        raise ModelUnavailable(f"Unknown algorithm '{algorithm}' for task type '{kind}'.")
    params = params or {}
    status = sklearn_status()
    if spec["requires_sklearn"]:
        if not status["available"]:
            raise ModelUnavailable(f"{spec['label']} requires scikit-learn, which is unavailable "
                                   f"({status.get('error')}). Choose a pure-Python algorithm instead.")
        return SklearnModel(kind, algorithm, params, seed)
    if status["available"] and params.get("backend") != "pure-python" and algorithm in ("ridge", "logistic", "kmeans"):
        return SklearnModel(kind, algorithm, params, seed)
    if algorithm == "ridge":
        return PureRidge(alpha=params.get("alpha", 1.0))
    if algorithm == "logistic":
        return PureLogistic(l2=params.get("l2", 1.0), class_weight=params.get("class_weight", "balanced"))
    if algorithm == "kmeans":
        return PureKMeans(k=params.get("k", 3), seed=seed)
    if algorithm == "robust_z":
        return RobustZAnomaly()
    raise ModelUnavailable(f"No implementation for {kind}/{algorithm}")


def available_algorithms() -> dict:
    status = sklearn_status()
    return {kind: [{"key": k, "label": v["label"], "available": (not v["requires_sklearn"]) or status["available"]}
                   for k, v in algs.items()] for kind, algs in ALGORITHMS.items()}
