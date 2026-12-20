"""Time-aware validation utilities: chronological splits, walk-forward folds, permutation importance."""
from __future__ import annotations

import random
from typing import Callable, Sequence


class ValidationError(ValueError):
    pass


def chronological_split(n: int, test_frac: float = 0.25, val_frac: float = 0.15, gap: int = 0) -> dict:
    """Train | gap | validation | gap | test, in time order (no shuffling)."""
    n_test = int(n * test_frac)
    n_val = int(n * val_frac)
    n_train = n - n_test - n_val - 2 * gap
    if n_train < 50 or n_test < 20:
        raise ValidationError(f"Not enough observations for a chronological split (n={n}, horizon gap={gap}).")
    train = range(0, n_train)
    val = range(n_train + gap, n_train + gap + n_val)
    test = range(n - n_test, n)
    return {"train": train, "validation": val, "test": test}


def walk_forward_splits(n: int, folds: int = 4, min_train_frac: float = 0.4, gap: int = 0) -> list[tuple[range, range]]:
    """Expanding-window walk-forward folds with a purge gap before every test block."""
    start_test = int(n * min_train_frac)
    block = (n - start_test) // folds
    if block < 20:
        raise ValidationError("Not enough observations for walk-forward validation.")
    out = []
    for k in range(folds):
        t0 = start_test + k * block
        t1 = n if k == folds - 1 else t0 + block
        train_end = t0 - gap
        if train_end < 50:
            continue
        out.append((range(0, train_end), range(t0, t1)))
    return out


def take(rows: Sequence, idx: range) -> list:
    return [rows[i] for i in idx]


def permutation_importance(predict: Callable[[list], list], x: Sequence[Sequence[float]], y: Sequence,
                           score: Callable[[Sequence, Sequence], float], names: Sequence[str],
                           repeats: int = 3, seed: int = 0, max_rows: int = 2000) -> list[dict]:
    """Model-agnostic importance: drop in ``score`` (higher-is-better) when a feature is shuffled."""
    rng = random.Random(seed)
    rows = list(range(len(x)))
    if len(rows) > max_rows:
        rows = sorted(rng.sample(rows, max_rows))
    xs = [list(x[i]) for i in rows]
    ys = [y[i] for i in rows]
    base = score(ys, predict(xs))
    out = []
    for j, name in enumerate(names):
        drops = []
        for _ in range(repeats):
            col = [r[j] for r in xs]
            rng.shuffle(col)
            xp = [r[:j] + [col[k]] + r[j + 1:] for k, r in enumerate(xs)]
            drops.append(base - score(ys, predict(xp)))
        out.append({"feature": name, "importance": round(sum(drops) / len(drops), 6)})
    return sorted(out, key=lambda d: -d["importance"])
