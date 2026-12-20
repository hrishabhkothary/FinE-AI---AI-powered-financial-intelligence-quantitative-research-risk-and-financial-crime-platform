"""Transaction fraud detection: streaming behavioural features, explainable rules, risk scoring.

Transactions must be fed in timestamp order.  State per account is bounded
(deques with maximum lengths, capped sets) so memory stays flat even for
hundreds of thousands of transactions.  A score is a *lead for human review*,
never proof of fraud.
"""
from __future__ import annotations

import math
from collections import deque
from copy import deepcopy
from datetime import datetime, timedelta

from ..quantitative.mathx import quantile, robust_z

DEFAULT_FRAUD_CONFIG = {
    "large_amount": 10_000.0, "large_amount_points": 15,
    "spike_z": 4.0, "spike_min_history": 5, "spike_points": 25,
    "velocity_1h": 5, "velocity_1h_points": 20,
    "velocity_24h": 20, "velocity_24h_points": 10,
    "unusual_hour_share": 0.02, "unusual_hour_min_history": 20, "unusual_hour_points": 10,
    "night_hours": [0, 1, 2, 3, 4],
    "repeat_count": 3, "repeat_points": 20,
    "new_country_points": 15,
    "travel_hours": 2.0, "travel_points": 25,
    "new_counterparty_pctl": 0.95, "new_counterparty_min_history": 10, "new_counterparty_points": 15,
    "high_risk_mcc": ["gambling", "crypto_exchange", "money_transfer", "gift_cards"], "high_risk_mcc_points": 10,
    "weight_rules": 1.0, "weight_anomaly": 30.0, "weight_model": 40.0,
    "alert_threshold": 50.0,
    "priority_critical": 80.0, "priority_high": 65.0, "priority_medium": 50.0,
}

BEHAVIOURAL_FEATURES = [
    "log_amount", "amount_robust_z", "count_1h", "count_24h", "log_sum_24h", "hours_since_last",
    "hour_rarity", "new_country", "new_counterparty", "repeat_24h", "cross_border", "night",
]


def merged_config(overrides: dict | None) -> dict:
    cfg = deepcopy(DEFAULT_FRAUD_CONFIG)
    for k, v in (overrides or {}).items():
        if k in cfg:
            cfg[k] = v
    return cfg


class _AccountState:
    __slots__ = ("amounts", "times", "hours", "n", "countries", "counterparties", "recent", "last")

    def __init__(self):
        self.amounts = deque(maxlen=100)
        self.times = deque()
        self.hours = [0] * 24
        self.n = 0
        self.countries = set()
        self.counterparties = set()
        self.recent = deque()  # (ts, amount, counterparty) within 24h
        self.last = None       # (ts, country, channel)


class BehaviouralFraudEngine:
    """Feed transactions in time order with :meth:`process`; returns features + rule indicators."""

    def __init__(self, config: dict | None = None):
        self.cfg = merged_config(config)
        self.state: dict = {}

    def process(self, tx: dict) -> tuple[list[float], list[dict]]:
        cfg = self.cfg
        ts: datetime = tx["timestamp"]
        amount = float(tx["amount"])
        acct = tx.get("from_account_id")
        indicators: list[dict] = []
        country = tx.get("origin_country") or tx.get("counterparty_country")
        home = tx.get("home_country")
        cp = tx.get("to_account_id") or tx.get("counterparty_name")
        mcc = (tx.get("merchant_category") or "").lower()

        if amount >= cfg["large_amount"]:
            indicators.append({"code": "F1_LARGE_AMOUNT", "label": "Large transaction amount", "points": cfg["large_amount_points"],
                               "detail": f"amount {amount:,.2f} >= threshold {cfg['large_amount']:,.0f}"})
        if mcc and mcc in cfg["high_risk_mcc"]:
            indicators.append({"code": "F10_HIGH_RISK_MCC", "label": "High-risk merchant category",
                               "points": cfg["high_risk_mcc_points"], "detail": f"merchant category '{mcc}'"})
        night = 1.0 if ts.hour in cfg["night_hours"] else 0.0

        if acct is None:  # no account context (e.g. anonymised card data) -> amount-only features
            feats = [math.log1p(max(amount, 0.0)), 0.0, 0.0, 0.0, 0.0, 720.0, 0.0, 0.0, 0.0, 0.0, 0.0, night]
            return feats, indicators

        st = self.state.get(acct)
        if st is None:
            st = self.state[acct] = _AccountState()
        while st.times and (ts - st.times[0]) > timedelta(hours=24):
            st.times.popleft()
        while st.recent and (ts - st.recent[0][0]) > timedelta(hours=24):
            st.recent.popleft()
        count_24h = len(st.times)
        count_1h = sum(1 for t in st.times if (ts - t) <= timedelta(hours=1))
        sum_24h = sum(a for _, a, _ in st.recent)

        # amounts are right-skewed (roughly log-normal), so spikes are measured on log-amounts
        z = (robust_z(math.log1p(amount), [math.log1p(a) for a in st.amounts])
             if len(st.amounts) >= cfg["spike_min_history"] else None)
        if z is not None and z >= cfg["spike_z"] and amount > 100:
            typical = sorted(st.amounts)[len(st.amounts) // 2]
            indicators.append({"code": "F2_AMOUNT_SPIKE", "label": "Amount far above account's normal behaviour",
                               "points": cfg["spike_points"],
                               "detail": f"robust z {z:.1f} on log-amount vs last {len(st.amounts)} (median {typical:,.2f})"})
        if count_1h + 1 >= cfg["velocity_1h"]:
            indicators.append({"code": "F3_VELOCITY_1H", "label": "High transaction velocity (1 hour)",
                               "points": cfg["velocity_1h_points"], "detail": f"{count_1h + 1} transactions within 60 minutes"})
        elif count_24h + 1 >= cfg["velocity_24h"]:
            indicators.append({"code": "F4_VELOCITY_24H", "label": "High transaction velocity (24 hours)",
                               "points": cfg["velocity_24h_points"], "detail": f"{count_24h + 1} transactions within 24 hours"})
        hour_share = st.hours[ts.hour] / st.n if st.n else 0.0
        if st.n >= cfg["unusual_hour_min_history"] and hour_share < cfg["unusual_hour_share"] and night:
            indicators.append({"code": "F5_UNUSUAL_HOUR", "label": "Unusual time of day for this account",
                               "points": cfg["unusual_hour_points"],
                               "detail": f"{ts.hour:02d}:00 used in {hour_share:.1%} of {st.n} prior transactions"})
        repeats = sum(1 for _, a, c in st.recent if c == cp and abs(a - amount) < 0.005)
        if cp is not None and repeats + 1 >= cfg["repeat_count"]:
            indicators.append({"code": "F6_REPEATED_TXN", "label": "Repeated identical transactions",
                               "points": cfg["repeat_points"], "detail": f"{repeats + 1} identical amounts to the same counterparty in 24h"})
        new_country = bool(country and st.n >= 5 and country not in st.countries and country != home)
        if new_country:
            indicators.append({"code": "F7_NEW_COUNTRY", "label": "First transaction in a new country",
                               "points": cfg["new_country_points"], "detail": f"country {country} not seen in account history"})
        if st.last and country and st.last[1] and country != st.last[1] and tx.get("channel") == "card" and st.last[2] == "card":
            gap_h = (ts - st.last[0]).total_seconds() / 3600.0
            if gap_h <= cfg["travel_hours"]:
                indicators.append({"code": "F8_IMPOSSIBLE_TRAVEL", "label": "Card used in two countries within a short time",
                                   "points": cfg["travel_points"], "detail": f"{st.last[1]} -> {country} within {gap_h:.1f}h"})
        new_cp = bool(cp is not None and st.n >= cfg["new_counterparty_min_history"] and cp not in st.counterparties)
        if new_cp and len(st.amounts) >= 10 and amount >= quantile(list(st.amounts), cfg["new_counterparty_pctl"]):
            indicators.append({"code": "F9_NEW_COUNTERPARTY_LARGE", "label": "Large payment to a first-time counterparty",
                               "points": cfg["new_counterparty_points"], "detail": "amount above the account's 95th percentile"})

        hours_since = (ts - st.last[0]).total_seconds() / 3600.0 if st.last else 720.0
        feats = [
            math.log1p(max(amount, 0.0)), max(-10.0, min(10.0, z if z is not None else 0.0)),
            float(count_1h), float(count_24h), math.log1p(sum_24h), min(hours_since, 720.0),
            1.0 - hour_share if st.n else 0.0, 1.0 if new_country else 0.0, 1.0 if new_cp else 0.0,
            float(repeats), 1.0 if (country and home and country != home) else 0.0, night,
        ]
        # update state AFTER computing features (no self-information leakage)
        st.amounts.append(amount)
        st.times.append(ts)
        st.recent.append((ts, amount, cp))
        st.hours[ts.hour] += 1
        st.n += 1
        if country and len(st.countries) < 50:
            st.countries.add(country)
        if cp is not None and len(st.counterparties) < 500:
            st.counterparties.add(cp)
        st.last = (ts, country, tx.get("channel"))
        return feats, indicators


def combine_score(rule_points: float, anomaly_pctl: float | None, model_prob: float | None, cfg: dict) -> float:
    s = rule_points * cfg["weight_rules"]
    if anomaly_pctl is not None:
        s += anomaly_pctl * cfg["weight_anomaly"]
    if model_prob is not None:
        s += model_prob * cfg["weight_model"]
    return round(min(100.0, s), 2)


def priority_for(score: float, cfg: dict) -> str:
    if score >= cfg["priority_critical"]:
        return "critical"
    if score >= cfg["priority_high"]:
        return "high"
    if score >= cfg["priority_medium"]:
        return "medium"
    return "low"


def explain(indicators: list[dict], anomaly_pctl: float | None, model_prob: float | None, model_name: str | None) -> str:
    parts = [f"{i['label']} ({i['detail']}) +{i['points']}" for i in indicators]
    if anomaly_pctl is not None and anomaly_pctl >= 0.9:
        parts.append(f"Behavioural anomaly score in the top {max(0.1, (1 - anomaly_pctl) * 100):.1f}% of this run")
    if model_prob is not None:
        parts.append(f"Supervised model probability {model_prob:.2f}" + (f" ({model_name})" if model_name else ""))
    return "; ".join(parts) if parts else "No individual indicator; score driven by combined weak signals."
