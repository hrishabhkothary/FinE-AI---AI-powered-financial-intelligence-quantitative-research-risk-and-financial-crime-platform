"""Explainable customer / entity AML risk scoring (0-100) with itemised components."""
from __future__ import annotations

import math
from datetime import datetime

CASH_INTENSIVE_INDUSTRIES = {
    "money services", "casino", "gambling", "precious metals", "jewellery", "car dealer", "cash-intensive retail",
    "crypto exchange", "real estate", "art dealer",
}
KYC_POINTS = {"low": 5.0, "medium": 15.0, "high": 25.0}


def category_for(score: float) -> str:
    if score >= 75:
        return "very_high"
    if score >= 50:
        return "high"
    if score >= 25:
        return "medium"
    return "low"


def score_entity(customer: dict, alerts: list[dict], now: datetime, high_risk_countries: list[str],
                 confirmed_cases: int = 0, half_life_days: float = 90.0) -> dict:
    """Return {'score', 'category', 'components': [...]} - every point is attributable."""
    comps = []

    def add(name, points, detail):
        if points:
            comps.append({"component": name, "points": round(points, 2), "detail": detail})

    kyc = (customer.get("kyc_risk") or "low").lower()
    add("KYC base risk", KYC_POINTS.get(kyc, 5.0), f"onboarding KYC rating '{kyc}'")
    country = (customer.get("country") or "").upper()
    if country and country in {c.upper() for c in high_risk_countries}:
        add("Jurisdiction", 20.0, f"customer domiciled in high-risk jurisdiction {country}")
    if customer.get("pep"):
        add("Politically exposed person", 15.0, "customer flagged as PEP")
    industry = (customer.get("industry") or "").lower()
    if industry in CASH_INTENSIVE_INDUSTRIES:
        add("Industry risk", 10.0, f"cash-intensive / higher-risk industry '{industry}'")
    alert_pts = 0.0
    for a in alerts:
        end = a.get("window_end") or now
        age = max(0.0, (now - end).total_seconds() / 86400.0)
        decay = math.exp(-math.log(2) * age / half_life_days)
        alert_pts += (a.get("score") or 50.0) / 100.0 * 12.0 * decay
    if alerts:
        add("Monitoring alerts", min(40.0, alert_pts),
            f"{len(alerts)} alert(s), recency-weighted (half-life {half_life_days:.0f} days)")
    if confirmed_cases:
        add("Investigation outcomes", min(15.0, 7.5 * confirmed_cases), f"{confirmed_cases} case(s) closed as suspicious")
    score = min(100.0, sum(c["points"] for c in comps))
    return {"score": round(score, 2), "category": category_for(score), "components": comps}
