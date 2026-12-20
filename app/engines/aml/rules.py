"""AML transaction-monitoring rules.

Input: compact transaction tuples ``Tx`` grouped per account and sorted by time.
Each rule returns *hits* with the evidence (transaction ids, totals, window)
an analyst needs to review.  Thresholds are configurable; defaults are
illustrative and must be calibrated by a compliance function before real use.
A hit is a lead for investigation - not a determination of money laundering.
"""
from __future__ import annotations

from collections import defaultdict, namedtuple
from copy import deepcopy
from datetime import timedelta

Tx = namedtuple("Tx", "id ts amount from_acct to_acct channel cp_country origin_country cp_name")

# FATF "High-Risk Jurisdictions subject to a Call for Action" (DPRK, Iran, Myanmar) - stable since 2020-2022.
# Users MUST keep this list current: https://www.fatf-gafi.org/en/countries/black-and-grey-lists.html
DEFAULT_HIGH_RISK_COUNTRIES = ["KP", "IR", "MM"]

DEFAULT_AML_CONFIG = {
    "structuring": {"enabled": True, "threshold": 10_000.0, "band": 0.15, "min_count": 3, "window_days": 7,
                    "channels": ["cash"], "score": 70},
    "rapid_movement": {"enabled": True, "min_inflow": 10_000.0, "outflow_ratio": 0.9, "window_hours": 48, "score": 65},
    "fan_in": {"enabled": True, "min_counterparties": 8, "window_days": 7, "min_total": 10_000.0, "score": 55},
    "fan_out": {"enabled": True, "min_counterparties": 8, "window_days": 7, "min_total": 10_000.0, "score": 55},
    "high_risk_jurisdiction": {"enabled": True, "countries": DEFAULT_HIGH_RISK_COUNTRIES, "min_amount": 1_000.0, "score": 75},
    "round_amounts": {"enabled": True, "multiple": 1_000.0, "min_amount": 3_000.0, "min_count": 4, "window_days": 30, "score": 40},
    "dormant_reactivation": {"enabled": True, "dormant_days": 90, "min_amount": 5_000.0, "window_days": 7, "score": 50},
    "profile_deviation": {"enabled": True, "multiplier": 3.0, "min_amount": 10_000.0, "score": 45},
    "round_trip": {"enabled": True, "max_hops": 4, "window_days": 10, "amount_tolerance": 0.25, "min_amount": 2_000.0,
                   "score": 80, "max_branching": 15},
}

RULE_META = {
    "structuring": ("AML-01", "Possible structuring below reporting threshold"),
    "rapid_movement": ("AML-02", "Rapid movement of funds (pass-through)"),
    "fan_in": ("AML-03", "Fan-in: many senders to one account"),
    "fan_out": ("AML-04", "Fan-out: one account to many beneficiaries"),
    "high_risk_jurisdiction": ("AML-05", "Transactions with high-risk jurisdictions"),
    "round_amounts": ("AML-06", "Repeated round-amount transactions"),
    "dormant_reactivation": ("AML-07", "Dormant account suddenly reactivated"),
    "profile_deviation": ("AML-08", "Activity far above declared KYC profile"),
    "round_trip": ("AML-09", "Round-tripping: funds return to origin"),
}


def merged_config(overrides: dict | None) -> dict:
    cfg = deepcopy(DEFAULT_AML_CONFIG)
    for rule, vals in (overrides or {}).items():
        if rule in cfg and isinstance(vals, dict):
            for k, v in vals.items():
                if k in cfg[rule]:
                    cfg[rule][k] = v
    return cfg


def _hit(rule, account, txs, score, explanation, evidence=None):
    code, name = RULE_META[rule]
    return {"rule_key": rule, "rule_code": code, "rule_name": name, "account_id": account,
            "window_start": min(t.ts for t in txs), "window_end": max(t.ts for t in txs),
            "total_amount": round(sum(t.amount for t in txs), 2), "transaction_ids": [t.id for t in txs],
            "score": float(score), "explanation": explanation, "evidence": evidence or {}}


def group_by_account(txs: list[Tx]) -> tuple[dict, dict]:
    inbound, outbound = defaultdict(list), defaultdict(list)
    for t in txs:
        if t.to_acct is not None:
            inbound[t.to_acct].append(t)
        if t.from_acct is not None:
            outbound[t.from_acct].append(t)
    for d in (inbound, outbound):
        for k in d:
            d[k].sort(key=lambda t: t.ts)
    return inbound, outbound


def rule_structuring(inbound, cfg):
    c = cfg["structuring"]
    lo, hi = c["threshold"] * (1 - c["band"]), c["threshold"]
    win = timedelta(days=c["window_days"])
    hits = []
    for acct, txs in inbound.items():
        cand = [t for t in txs if (t.channel or "").lower() in c["channels"] and lo <= t.amount < hi]
        i = 0
        while i < len(cand):
            j = i
            while j + 1 < len(cand) and cand[j + 1].ts - cand[i].ts <= win:
                j += 1
            group = cand[i:j + 1]
            total = sum(t.amount for t in group)
            if len(group) >= c["min_count"] and total >= c["threshold"]:
                hits.append(_hit("structuring", acct, group, c["score"],
                                 f"{len(group)} cash deposits between {lo:,.0f} and {hi:,.0f} within {c['window_days']} days "
                                 f"(total {total:,.2f}) - each individually below the {hi:,.0f} reporting threshold.",
                                 {"deposits": len(group), "threshold": hi}))
                i = j + 1
            else:
                i += 1
    return hits


def rule_rapid_movement(inbound, outbound, cfg):
    c = cfg["rapid_movement"]
    win = timedelta(hours=c["window_hours"])
    hits = []
    for acct, ins in inbound.items():
        outs = outbound.get(acct, [])
        if not outs:
            continue
        used_until = None
        for t in ins:
            if t.amount < c["min_inflow"] or (used_until and t.ts <= used_until):
                continue
            following = [o for o in outs if t.ts <= o.ts <= t.ts + win]
            out_total = sum(o.amount for o in following)
            if out_total >= c["outflow_ratio"] * t.amount:
                ratio = out_total / t.amount
                hits.append(_hit("rapid_movement", acct, [t] + following, c["score"],
                                 f"Inflow of {t.amount:,.2f} followed by outflows of {out_total:,.2f} ({ratio:.0%}) within "
                                 f"{c['window_hours']} hours - funds passed through the account.",
                                 {"inflow": t.amount, "outflow": round(out_total, 2), "ratio": round(ratio, 3)}))
                used_until = following[-1].ts
    return hits


def _fan(groups, cfg_key, cfg, direction):
    c = cfg[cfg_key]
    win = timedelta(days=c["window_days"])
    hits = []
    for acct, txs in groups.items():
        i = 0
        while i < len(txs):
            j = i
            while j + 1 < len(txs) and txs[j + 1].ts - txs[i].ts <= win:
                j += 1
            group = txs[i:j + 1]
            parties = {(t.from_acct if direction == "in" else t.to_acct) or t.cp_name for t in group}
            parties.discard(None)
            total = sum(t.amount for t in group)
            if len(parties) >= c["min_counterparties"] and total >= c["min_total"]:
                word = "senders" if direction == "in" else "beneficiaries"
                hits.append(_hit(cfg_key, acct, group, c["score"],
                                 f"{len(parties)} distinct {word} within {c['window_days']} days, total {total:,.2f}.",
                                 {"distinct_counterparties": len(parties)}))
                i = j + 1
            else:
                i += 1
    return hits


def rule_high_risk(inbound, outbound, cfg):
    c = cfg["high_risk_jurisdiction"]
    countries = {x.upper() for x in c["countries"]}
    hits = []
    for groups in (inbound, outbound):
        for acct, txs in groups.items():
            flagged = [t for t in txs if t.amount >= c["min_amount"] and
                       ((t.cp_country or "").upper() in countries or (t.origin_country or "").upper() in countries)]
            by_month = defaultdict(list)
            for t in flagged:
                by_month[(t.ts.year, t.ts.month)].append(t)
            for (y, m), group in by_month.items():
                cs = sorted({(t.cp_country or t.origin_country or "").upper() for t in group})
                hits.append(_hit("high_risk_jurisdiction", acct, group, c["score"],
                                 f"{len(group)} transaction(s) totalling {sum(t.amount for t in group):,.2f} involving "
                                 f"high-risk jurisdiction(s) {', '.join(cs)} in {y}-{m:02d}.",
                                 {"countries": cs, "month": f"{y}-{m:02d}"}))
    return hits


def rule_round_amounts(inbound, outbound, cfg):
    c = cfg["round_amounts"]
    win = timedelta(days=c["window_days"])
    hits = []
    for acct in set(inbound) | set(outbound):
        txs = sorted([t for t in inbound.get(acct, []) + outbound.get(acct, [])
                      if t.amount >= c["min_amount"] and abs(t.amount % c["multiple"]) < 0.005], key=lambda t: t.ts)
        i = 0
        while i < len(txs):
            j = i
            while j + 1 < len(txs) and txs[j + 1].ts - txs[i].ts <= win:
                j += 1
            group = txs[i:j + 1]
            if len(group) >= c["min_count"]:
                hits.append(_hit("round_amounts", acct, group, c["score"],
                                 f"{len(group)} transactions in exact multiples of {c['multiple']:,.0f} within "
                                 f"{c['window_days']} days.", {"count": len(group)}))
                i = j + 1
            else:
                i += 1
    return hits


def rule_dormant(inbound, outbound, cfg):
    c = cfg["dormant_reactivation"]
    gap = timedelta(days=c["dormant_days"])
    win = timedelta(days=c["window_days"])
    hits = []
    for acct in set(inbound) | set(outbound):
        txs = sorted(inbound.get(acct, []) + outbound.get(acct, []), key=lambda t: t.ts)
        for k in range(1, len(txs)):
            if txs[k].ts - txs[k - 1].ts >= gap:
                burst = [t for t in txs[k:] if t.ts - txs[k].ts <= win]
                total = sum(t.amount for t in burst)
                if total >= c["min_amount"]:
                    idle = (txs[k].ts - txs[k - 1].ts).days
                    hits.append(_hit("dormant_reactivation", acct, burst, c["score"],
                                     f"Account inactive for {idle} days, then {len(burst)} transaction(s) totalling "
                                     f"{total:,.2f} within {c['window_days']} days.", {"idle_days": idle}))
    return hits


def rule_profile_deviation(inbound, outbound, cfg, declared: dict):
    c = cfg["profile_deviation"]
    hits = []
    for acct, expected in declared.items():
        if not expected or expected <= 0:
            continue
        months = defaultdict(list)
        for t in inbound.get(acct, []) + outbound.get(acct, []):
            months[(t.ts.year, t.ts.month)].append(t)
        for (y, m), group in months.items():
            total = sum(t.amount for t in group)
            if total >= c["min_amount"] and total > c["multiplier"] * expected:
                hits.append(_hit("profile_deviation", acct, group, c["score"],
                                 f"Monthly turnover {total:,.2f} in {y}-{m:02d} is {total / expected:.1f}x the declared "
                                 f"monthly volume of {expected:,.0f}.", {"declared": expected, "ratio": round(total / expected, 2)}))
    return hits


def rule_round_trip(outbound, cfg):
    c = cfg["round_trip"]
    win = timedelta(days=c["window_days"])
    hits, seen = [], set()
    for origin, txs in outbound.items():
        for first in txs:
            if first.amount < c["min_amount"] or first.to_acct is None or first.id in seen:
                continue
            stack = [(first.to_acct, first.ts, [first])]
            while stack:
                node, ts, path = stack.pop()
                if len(path) >= c["max_hops"]:
                    continue
                nexts = [t for t in outbound.get(node, []) if ts < t.ts <= first.ts + win and t.to_acct is not None
                         and abs(t.amount - first.amount) <= c["amount_tolerance"] * first.amount][: c["max_branching"]]
                for t in nexts:
                    if t.to_acct == origin:
                        cycle = path + [t]
                        if any(x.id in seen for x in cycle):
                            continue
                        seen.update(x.id for x in cycle)
                        route = " -> ".join([str(origin)] + [str(x.to_acct) for x in cycle])
                        hits.append(_hit("round_trip", origin, cycle, c["score"],
                                         f"Funds of {first.amount:,.2f} returned to the originating account through "
                                         f"{len(cycle)} hops within {c['window_days']} days (route {route}).",
                                         {"hops": len(cycle), "route_account_ids": [origin] + [x.to_acct for x in cycle]}))
                        stack = []
                        break
                    if t.to_acct not in {p.from_acct for p in path}:
                        stack.append((t.to_acct, t.ts, path + [t]))
    return hits


def run_rules(txs: list[Tx], config: dict | None = None, declared_volume: dict | None = None) -> dict:
    """Execute all enabled rules. Returns {'hits': [...], 'counts': {rule_key: n}}."""
    cfg = merged_config(config)
    inbound, outbound = group_by_account(txs)
    hits: list[dict] = []
    runners = {
        "structuring": lambda: rule_structuring(inbound, cfg),
        "rapid_movement": lambda: rule_rapid_movement(inbound, outbound, cfg),
        "fan_in": lambda: _fan(inbound, "fan_in", cfg, "in"),
        "fan_out": lambda: _fan(outbound, "fan_out", cfg, "out"),
        "high_risk_jurisdiction": lambda: rule_high_risk(inbound, outbound, cfg),
        "round_amounts": lambda: rule_round_amounts(inbound, outbound, cfg),
        "dormant_reactivation": lambda: rule_dormant(inbound, outbound, cfg),
        "profile_deviation": lambda: rule_profile_deviation(inbound, outbound, cfg, declared_volume or {}),
        "round_trip": lambda: rule_round_trip(outbound, cfg),
    }
    counts = {}
    for key, fn in runners.items():
        if cfg[key].get("enabled", True):
            res = fn()
            counts[key] = len(res)
            hits.extend(res)
        else:
            counts[key] = 0
    return {"hits": hits, "counts": counts, "config": cfg}
