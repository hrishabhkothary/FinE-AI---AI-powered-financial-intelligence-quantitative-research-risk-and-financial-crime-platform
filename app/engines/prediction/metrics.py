"""Model evaluation metrics (pure Python, identical for every model backend)."""
from __future__ import annotations

import math
from typing import Sequence

from ..quantitative.mathx import mean, round_or_none


def mae(y: Sequence[float], p: Sequence[float]) -> float:
    return math.fsum(abs(a - b) for a, b in zip(y, p)) / len(y)


def rmse(y: Sequence[float], p: Sequence[float]) -> float:
    return math.sqrt(math.fsum((a - b) ** 2 for a, b in zip(y, p)) / len(y))


def r2(y: Sequence[float], p: Sequence[float]) -> float | None:
    ybar = mean(y)
    ss_tot = math.fsum((a - ybar) ** 2 for a in y)
    if ss_tot == 0:
        return None
    return 1.0 - math.fsum((a - b) ** 2 for a, b in zip(y, p)) / ss_tot


def directional_accuracy(y: Sequence[float], p: Sequence[float]) -> float:
    return sum(1 for a, b in zip(y, p) if (a > 0) == (b > 0)) / len(y)


def qlike(realized_vol: Sequence[float], forecast_vol: Sequence[float]) -> float | None:
    """QLIKE loss on variances (robust volatility-forecast loss; lower is better)."""
    vals = []
    for rv, fv in zip(realized_vol, forecast_vol):
        if rv and fv and rv > 0 and fv > 0:
            ratio = (rv * rv) / (fv * fv)
            vals.append(ratio - math.log(ratio) - 1.0)
    return mean(vals) if vals else None


def regression_report(y: Sequence[float], p: Sequence[float]) -> dict:
    return {"mae": round_or_none(mae(y, p), 8), "rmse": round_or_none(rmse(y, p), 8),
            "r2": round_or_none(r2(y, p), 6), "directional_accuracy": round_or_none(directional_accuracy(y, p), 4),
            "n": len(y)}


def _avg_ranks(scores: Sequence[float]) -> list[float]:
    order = sorted(range(len(scores)), key=lambda i: scores[i])
    ranks = [0.0] * len(scores)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and scores[order[j + 1]] == scores[order[i]]:
            j += 1
        r = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[order[k]] = r
        i = j + 1
    return ranks


def roc_auc(y: Sequence[int], scores: Sequence[float]) -> float | None:
    pos = sum(1 for v in y if v)
    neg = len(y) - pos
    if pos == 0 or neg == 0:
        return None
    ranks = _avg_ranks(scores)
    rank_sum = math.fsum(r for r, v in zip(ranks, y) if v)
    return (rank_sum - pos * (pos + 1) / 2.0) / (pos * neg)


def average_precision(y: Sequence[int], scores: Sequence[float]) -> float | None:
    """Area under the precision-recall curve (step-wise average precision)."""
    pos = sum(1 for v in y if v)
    if pos == 0:
        return None
    tp = fp = 0
    ap = 0.0
    prev_recall = 0.0
    pairs = sorted(zip(scores, y), key=lambda t: -t[0])
    i = 0
    while i < len(pairs):
        j = i
        while j < len(pairs) and pairs[j][0] == pairs[i][0]:
            if pairs[j][1]:
                tp += 1
            else:
                fp += 1
            j += 1
        recall = tp / pos
        precision = tp / (tp + fp)
        ap += (recall - prev_recall) * precision
        prev_recall = recall
        i = j
    return ap


def confusion(y: Sequence[int], yhat: Sequence[int]) -> dict:
    tp = sum(1 for a, b in zip(y, yhat) if a and b)
    fp = sum(1 for a, b in zip(y, yhat) if not a and b)
    fn = sum(1 for a, b in zip(y, yhat) if a and not b)
    tn = len(y) - tp - fp - fn
    return {"tp": tp, "fp": fp, "fn": fn, "tn": tn}


def classification_report(y: Sequence[int], prob: Sequence[float], threshold: float = 0.5) -> dict:
    yhat = [1 if p >= threshold else 0 for p in prob]
    c = confusion(y, yhat)
    prec = c["tp"] / (c["tp"] + c["fp"]) if (c["tp"] + c["fp"]) else 0.0
    rec = c["tp"] / (c["tp"] + c["fn"]) if (c["tp"] + c["fn"]) else 0.0
    f1 = 2 * prec * rec / (prec + rec) if (prec + rec) else 0.0
    eps = 1e-12
    ll = -mean([a * math.log(max(p, eps)) + (1 - a) * math.log(max(1 - p, eps)) for a, p in zip(y, prob)])
    return {
        "threshold": round_or_none(threshold, 4),
        "accuracy": round_or_none((c["tp"] + c["tn"]) / len(y), 4),
        "precision": round_or_none(prec, 4), "recall": round_or_none(rec, 4), "f1": round_or_none(f1, 4),
        "roc_auc": round_or_none(roc_auc(y, prob), 4), "pr_auc": round_or_none(average_precision(y, prob), 4),
        "log_loss": round_or_none(ll, 5), "brier": round_or_none(mean([(p - a) ** 2 for a, p in zip(y, prob)]), 5),
        "base_rate": round_or_none(sum(y) / len(y), 5), "n": len(y), "positives": int(sum(y)),
        "confusion": c,
    }


def best_f1_threshold(y: Sequence[int], prob: Sequence[float]) -> float:
    """Threshold maximising F1 (chosen on validation data, never on the test set)."""
    pos = sum(y)
    if pos == 0:
        return 0.5
    pairs = sorted(zip(prob, y), key=lambda t: -t[0])
    tp = fp = 0
    best_f1, best_t = -1.0, 0.5
    for p, lab in pairs:
        if lab:
            tp += 1
        else:
            fp += 1
        prec, rec = tp / (tp + fp), tp / pos
        f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
        if f1 > best_f1:
            best_f1, best_t = f1, p
    return best_t


def precision_at_k(y: Sequence[int], scores: Sequence[float], k: int) -> float | None:
    if k <= 0 or not y:
        return None
    top = sorted(zip(scores, y), key=lambda t: -t[0])[:k]
    return sum(lab for _, lab in top) / len(top)


def curve_points(y: Sequence[int], scores: Sequence[float], max_points: int = 60) -> dict:
    """Downsampled ROC and precision-recall curves for charting."""
    pos = sum(y)
    neg = len(y) - pos
    if pos == 0 or neg == 0:
        return {"roc": [], "pr": []}
    pairs = sorted(zip(scores, y), key=lambda t: -t[0])
    tp = fp = 0
    roc, pr = [[0.0, 0.0]], []
    step = max(1, len(pairs) // max_points)
    for i, (_, lab) in enumerate(pairs, 1):
        if lab:
            tp += 1
        else:
            fp += 1
        if i % step == 0 or i == len(pairs):
            roc.append([round(fp / neg, 4), round(tp / pos, 4)])
            pr.append([round(tp / pos, 4), round(tp / (tp + fp), 4)])
    return {"roc": roc, "pr": pr}


def psi(expected: Sequence[float], actual: Sequence[float], bins: int = 10) -> float | None:
    """Population Stability Index between a reference and a recent sample (drift monitor)."""
    if len(expected) < bins * 5 or len(actual) < bins:
        return None
    s = sorted(expected)
    edges = [s[int(len(s) * k / bins)] for k in range(1, bins)]

    def dist(xs):
        counts = [0] * bins
        for x in xs:
            k = 0
            while k < bins - 1 and x > edges[k]:
                k += 1
            counts[k] += 1
        return [max(c / len(xs), 1e-4) for c in counts]

    e, a = dist(expected), dist(actual)
    return math.fsum((ai - ei) * math.log(ai / ei) for ei, ai in zip(e, a))
