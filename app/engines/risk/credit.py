"""Credit-risk toolkit: German Credit parsing/encoding, PD grading, EAD/LGD/ECL, discrimination stats.

Data set: Statlog (German Credit Data), H. Hofmann (1994), UCI Machine Learning
Repository, DOI 10.24432/C5NC77, licensed CC BY 4.0.  Label 1 = good, 2 = bad.

Responsible-use choice: attribute 9 (personal status AND sex) and attribute 20
(foreign worker) are EXCLUDED from model features because they encode
protected characteristics; they are retained only as descriptive data.
"""
from __future__ import annotations

from typing import Sequence

from ..quantitative.mathx import round_or_none

COLUMNS = [
    "checking_status", "duration_months", "credit_history", "purpose", "credit_amount", "savings",
    "employment_since", "installment_rate", "personal_status_sex", "other_debtors", "residence_since",
    "property", "age", "other_installment_plans", "housing", "existing_credits", "job",
    "people_liable", "telephone", "foreign_worker",
]
NUMERIC = ["duration_months", "credit_amount", "installment_rate", "residence_since", "age",
           "existing_credits", "people_liable"]
EXCLUDED_FROM_MODEL = ["personal_status_sex", "foreign_worker"]
CATEGORICAL = [c for c in COLUMNS if c not in NUMERIC and c not in EXCLUDED_FROM_MODEL]

CODE_LABELS = {
    "A11": "< 0 DM", "A12": "0-200 DM", "A13": ">= 200 DM / salary", "A14": "no checking account",
    "A30": "no credits / all paid", "A31": "all paid at this bank", "A32": "existing paid duly",
    "A33": "past delays", "A34": "critical account", "A40": "car (new)", "A41": "car (used)",
    "A42": "furniture/equipment", "A43": "radio/TV", "A44": "appliances", "A45": "repairs",
    "A46": "education", "A47": "vacation", "A48": "retraining", "A49": "business", "A410": "other",
    "A61": "< 100 DM", "A62": "100-500 DM", "A63": "500-1000 DM", "A64": ">= 1000 DM", "A65": "unknown/none",
    "A71": "unemployed", "A72": "< 1 year", "A73": "1-4 years", "A74": "4-7 years", "A75": ">= 7 years",
    "A101": "none", "A102": "co-applicant", "A103": "guarantor", "A121": "real estate",
    "A122": "savings agreement/life insurance", "A123": "car or other", "A124": "unknown/none",
    "A141": "bank", "A142": "stores", "A143": "none", "A151": "rent", "A152": "own", "A153": "for free",
    "A171": "unemployed/unskilled non-resident", "A172": "unskilled resident", "A173": "skilled employee",
    "A174": "management/self-employed", "A191": "none", "A192": "yes, registered",
}

# Illustrative internal rating scale (PD upper bounds).  Not a regulatory master scale.
GRADE_BANDS = [(0.02, "G1"), (0.05, "G2"), (0.10, "G3"), (0.20, "G4"), (0.35, "G5"), (0.50, "G6"), (1.01, "G7")]


class CreditDataError(ValueError):
    pass


def parse_german(text: str) -> list[dict]:
    rows = []
    for ln, line in enumerate(text.splitlines(), 1):
        parts = line.split()
        if not parts:
            continue
        if len(parts) != 21:
            raise CreditDataError(f"line {ln}: expected 21 fields, found {len(parts)}")
        rec = {}
        for col, val in zip(COLUMNS, parts[:20]):
            rec[col] = float(val) if col in NUMERIC else val
        label = int(parts[20])
        if label not in (1, 2):
            raise CreditDataError(f"line {ln}: label must be 1 or 2")
        rec["default_flag"] = 1 if label == 2 else 0
        rows.append(rec)
    if not rows:
        raise CreditDataError("no records found")
    return rows


def build_encoder(rows: Sequence[dict]) -> dict:
    """One-hot (drop first level) for categoricals + standardisation stats for numerics."""
    levels = {c: sorted({r[c] for r in rows}) for c in CATEGORICAL}
    stats = {}
    for c in NUMERIC:
        vals = [float(r[c]) for r in rows]
        m = sum(vals) / len(vals)
        sd = (sum((v - m) ** 2 for v in vals) / max(len(vals) - 1, 1)) ** 0.5 or 1.0
        stats[c] = (m, sd)
    names = [f"{c}" for c in NUMERIC] + [f"{c}={lv}" for c in CATEGORICAL for lv in levels[c][1:]]
    return {"levels": levels, "stats": stats, "feature_names": names}


def encode(rows: Sequence[dict], enc: dict) -> list[list[float]]:
    out = []
    for r in rows:
        x = [(float(r[c]) - enc["stats"][c][0]) / enc["stats"][c][1] for c in NUMERIC]
        for c in CATEGORICAL:
            x.extend(1.0 if r[c] == lv else 0.0 for lv in enc["levels"][c][1:])
        out.append(x)
    return out


def grade_for(pd: float) -> str:
    for bound, g in GRADE_BANDS:
        if pd < bound:
            return g
    return GRADE_BANDS[-1][1]


def expected_credit_loss(pd: float, lgd: float, ead: float) -> float:
    return pd * lgd * ead


def ks_statistic(y: Sequence[int], scores: Sequence[float]) -> float:
    """Kolmogorov-Smirnov separation between score distributions of defaulters and non-defaulters."""
    pos = sum(y)
    neg = len(y) - pos
    if pos == 0 or neg == 0:
        return 0.0
    tp = fp = 0
    best = 0.0
    for s, lab in sorted(zip(scores, y), key=lambda t: -t[0]):
        if lab:
            tp += 1
        else:
            fp += 1
        best = max(best, abs(tp / pos - fp / neg))
    return best


def calibration_table(y: Sequence[int], p: Sequence[float], bins: int = 10) -> list[dict]:
    pairs = sorted(zip(p, y))
    size = max(1, len(pairs) // bins)
    out = []
    for b in range(bins):
        chunk = pairs[b * size:(b + 1) * size] if b < bins - 1 else pairs[b * size:]
        if not chunk:
            continue
        out.append({"bucket": b + 1, "count": len(chunk),
                    "mean_predicted_pd": round_or_none(sum(c[0] for c in chunk) / len(chunk), 4),
                    "observed_default_rate": round_or_none(sum(c[1] for c in chunk) / len(chunk), 4)})
    return out


def portfolio_ecl_summary(exposures: Sequence[dict]) -> dict:
    """Aggregate scored exposures: totals and breakdown by grade."""
    by_grade: dict = {}
    tot_ead = tot_ecl = 0.0
    for e in exposures:
        g = e.get("risk_grade") or "unrated"
        d = by_grade.setdefault(g, {"grade": g, "count": 0, "ead": 0.0, "ecl": 0.0, "pd_sum": 0.0, "defaults": 0})
        d["count"] += 1
        d["ead"] += e.get("ead") or 0.0
        d["ecl"] += e.get("ecl") or 0.0
        d["pd_sum"] += e.get("pd") or 0.0
        d["defaults"] += e.get("default_flag") or 0
        tot_ead += e.get("ead") or 0.0
        tot_ecl += e.get("ecl") or 0.0
    grades = []
    for g in sorted(by_grade):
        d = by_grade[g]
        grades.append({"grade": g, "count": d["count"], "ead": round(d["ead"], 2), "ecl": round(d["ecl"], 2),
                       "avg_pd": round_or_none(d["pd_sum"] / d["count"], 4),
                       "observed_default_rate": round_or_none(d["defaults"] / d["count"], 4),
                       "ecl_rate": round_or_none(d["ecl"] / d["ead"] if d["ead"] else None, 4)})
    return {"total_ead": round(tot_ead, 2), "total_ecl": round(tot_ecl, 2),
            "ecl_rate": round_or_none(tot_ecl / tot_ead if tot_ead else None, 4),
            "exposures": len(exposures), "by_grade": grades}
