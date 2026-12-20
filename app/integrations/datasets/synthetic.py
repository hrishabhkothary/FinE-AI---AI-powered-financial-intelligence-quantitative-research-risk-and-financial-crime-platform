"""SYNTHETIC test-data generators (clearly labelled; never real observations).

1. ``generate_transactions`` - customers, accounts and transactions with injected,
   ground-truth-labelled AML and fraud typologies.  Real customer-level AML data is
   not publicly available (privacy law), so synthetic data with known typologies is
   the standard way to test monitoring logic and measure detection quality.
2. ``generate_market`` - an OFFLINE fallback OHLCV set (symbols prefixed 'SYN-') used
   only when no internet connection is available during setup.
All records are flagged ``is_synthetic`` / data_nature='synthetic' and the UI shows a badge.
"""
from __future__ import annotations

import math
import random
from datetime import date, datetime, timedelta

FIRST = ["Alex", "Maria", "Daniel", "Priya", "Chen", "Fatima", "Lucas", "Sofia", "Omar", "Elena", "Kenji", "Aisha",
         "Noah", "Grace", "Mateo", "Hannah", "Ravi", "Leila", "Samuel", "Ines", "Tomas", "Mei", "Victor", "Nadia"]
LAST = ["Morgan", "Silva", "Novak", "Sharma", "Wang", "Haddad", "Becker", "Rossi", "Khan", "Petrova", "Tanaka",
        "Okafor", "Lindqvist", "Moreau", "Garcia", "Kowalski", "Iyer", "Haas", "Duarte", "Larsen", "Costa", "Ibrahim"]
BIZ_A = ["Atlas", "Harborline", "Summitview", "Cedarbrook", "Pioneer Ridge", "Meridian Bay", "Silverlake", "Bluewater",
         "Granite Peak", "Evergreen Field", "Northgate", "Riverside"]
BIZ_B = ["Logistics", "Trading", "Imports", "Consulting", "Foods", "Motors", "Textiles", "Electronics", "Jewellers",
         "Money Services", "Auto Sales", "Software"]
INDUSTRY_OF = {"Logistics": "logistics", "Trading": "wholesale trade", "Imports": "wholesale trade",
               "Consulting": "professional services", "Foods": "restaurant", "Motors": "car dealer",
               "Textiles": "manufacturing", "Electronics": "retail", "Jewellers": "jewellery",
               "Money Services": "money services", "Auto Sales": "car dealer", "Software": "software"}
COUNTRIES = ["US"] * 14 + ["GB", "DE", "IN", "SG", "AE", "MX", "CA", "FR"]
MCC = ["grocery", "fuel", "restaurants", "online_retail", "travel", "utilities", "pharmacy", "electronics"]
HIGH_RISK = ["IR", "KP", "MM"]


def generate_transactions(n_customers: int = 220, days: int = 150, seed: int = 42, end: date | None = None) -> dict:
    rng = random.Random(seed)
    end_dt = datetime.combine(end or date.today(), datetime.min.time())
    start_dt = end_dt - timedelta(days=days)
    customers, accounts, txs = [], [], []
    tx_counter = [0]

    def ts_between(a: datetime, b: datetime, business_hours=True) -> datetime:
        span = max(1, int((b - a).total_seconds()))
        t = a + timedelta(seconds=rng.randrange(span))
        if business_hours and rng.random() < 0.85:
            t = t.replace(hour=rng.randint(8, 20), minute=rng.randint(0, 59))
        return t

    def add_tx(ts, amount, frm=None, to=None, channel="ach", mcc=None, cp_name=None, cp_country=None,
               origin=None, typology=None, kind=None):
        tx_counter[0] += 1
        txs.append({
            "external_id": f"SYN-TX-{tx_counter[0]:07d}", "timestamp": ts, "from_account": frm, "to_account": to,
            "amount": round(amount, 2), "currency": "USD", "channel": channel, "merchant_category": mcc,
            "counterparty_name": cp_name, "counterparty_country": cp_country, "origin_country": origin,
            "label": 1 if typology else 0, "label_kind": kind, "typology": typology,
        })

    for i in range(n_customers):
        is_biz = rng.random() < 0.22
        if is_biz:
            b = rng.choice(BIZ_B)
            name = f"{rng.choice(BIZ_A)} {b} {rng.choice(['LLC', 'Ltd', 'Inc'])}"
            industry = INDUSTRY_OF[b]
            declared = rng.choice([20_000, 40_000, 75_000, 150_000, 300_000])
        else:
            name = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
            industry = None
            declared = rng.choice([2_500, 4_000, 6_000, 9_000, 15_000])
        r = rng.random()
        customers.append({
            "external_ref": f"SYN-C{i + 1:05d}", "name": name, "entity_type": "business" if is_biz else "individual",
            "country": rng.choice(COUNTRIES), "industry": industry, "declared_monthly_volume": float(declared),
            "onboarding_date": (start_dt - timedelta(days=rng.randint(60, 2000))).date(),
            "pep": rng.random() < 0.02, "kyc_risk": "high" if r < 0.05 else ("medium" if r < 0.3 else "low"),
        })
        for k in range(1 if rng.random() < 0.75 else 2):
            accounts.append({"account_ref": f"SYN-A{i + 1:05d}-{k + 1}", "customer_ref": f"SYN-C{i + 1:05d}",
                             "account_type": "business" if is_biz else ("checking" if k == 0 else "savings"),
                             "country": customers[-1]["country"], "opened_date": customers[-1]["onboarding_date"]})

    acct_by_cust: dict = {}
    for a in accounts:
        acct_by_cust.setdefault(a["customer_ref"], []).append(a["account_ref"])
    cust_of = {c["external_ref"]: c for c in customers}
    all_accts = [a["account_ref"] for a in accounts]
    special = set()  # accounts reserved for typologies (kept free of conflicting patterns)

    # ---- normal behaviour --------------------------------------------------------
    dormant_accts = set(rng.sample(all_accts, 3))
    active_accts = [a for a in all_accts if a not in dormant_accts]
    for a in accounts:
        ref, c = a["account_ref"], cust_of[a["customer_ref"]]
        home = c["country"]
        biz = c["entity_type"] == "business"
        dormant = ref in dormant_accts
        day = start_dt
        while day < end_dt:
            if dormant and day > start_dt + timedelta(days=10):
                break  # dormant accounts go quiet after the first days
            if biz:  # receipts and supplier payments consistent with the declared KYC monthly volume
                daily_in = c["declared_monthly_volume"] / 30.0
                for _ in range(rng.randint(1, 5)):
                    add_tx(ts_between(day, day + timedelta(days=1)), rng.lognormvariate(math.log(daily_in / 3.0) - 0.18, 0.6),
                           None, ref, rng.choice(["card_settlement", "ach", "wire"]), cp_name="Customer receipts", origin=home)
                if rng.random() < 0.35:
                    add_tx(ts_between(day, day + timedelta(days=1)),
                           rng.lognormvariate(math.log(daily_in * 0.8 / 0.35) - 0.125, 0.5), ref, None, "wire",
                           cp_name=f"Supplier {rng.randint(1, 40)}", cp_country=rng.choice([home] * 6 + ["CN", "DE", "MX"]),
                           origin=home)
            else:
                if day.day == 1:
                    add_tx(day.replace(hour=6), c["declared_monthly_volume"] * rng.uniform(0.6, 0.9), None, ref, "ach",
                           cp_name="Payroll employer", origin=home)
                for _ in range(rng.choices([0, 1, 2, 3], [0.25, 0.35, 0.25, 0.15])[0]):
                    add_tx(ts_between(day, day + timedelta(days=1)), rng.lognormvariate(3.6, 0.9), ref, None, "card",
                           mcc=rng.choice(MCC), cp_name="Merchant", origin=home)
                if rng.random() < 0.05:
                    other = rng.choice(active_accts)
                    if other != ref:
                        add_tx(ts_between(day, day + timedelta(days=1)), rng.lognormvariate(4.8, 0.7), ref, other, "p2p",
                               origin=home)
                if rng.random() < 0.04:
                    add_tx(ts_between(day, day + timedelta(days=1)), float(rng.choice([40, 60, 100, 200])), ref, None,
                           "atm_withdrawal", origin=home)
            day += timedelta(days=1)

    def pick(n):
        pool = [a for a in all_accts if a not in special and a not in dormant_accts]
        chosen = rng.sample(pool, min(n, len(pool)))  # small populations get fewer injected typologies
        special.update(chosen)
        return chosen

    late = start_dt + timedelta(days=14)  # typologies are spread over the whole period (after a 2-week history warm-up)
    # ---- AML typologies -----------------------------------------------------------
    for ref in pick(6):  # structuring: cash deposits just under 10,000
        t0 = ts_between(late, end_dt - timedelta(days=8))
        for k in range(rng.randint(3, 5)):
            add_tx(t0 + timedelta(days=k, hours=rng.randint(0, 5)), rng.uniform(8_600, 9_900), None, ref, "cash",
                   origin="US", typology="structuring", kind="laundering")
    for ref in pick(5):  # pass-through / money mule
        t0 = ts_between(late, end_dt - timedelta(days=3))
        amt = rng.uniform(15_000, 60_000)
        add_tx(t0, amt, None, ref, "wire", cp_name="Inbound remitter", cp_country=rng.choice(["AE", "SG", "GB"]),
               origin="US", typology="rapid_movement", kind="laundering")
        parts = rng.randint(2, 3)
        for k in range(parts):
            add_tx(t0 + timedelta(hours=6 + 8 * k), amt * rng.uniform(0.92, 0.98) / parts, ref, None, "wire",
                   cp_name=f"Beneficiary {rng.randint(100, 999)}", cp_country=rng.choice(["MX", "HK", "AE"]),
                   origin="US", typology="rapid_movement", kind="laundering")
    for ref in pick(3):  # fan-in
        t0 = ts_between(late, end_dt - timedelta(days=6))
        senders = rng.sample([a for a in active_accts if a != ref], 12)
        for k, s in enumerate(senders):
            add_tx(t0 + timedelta(hours=8 * k), rng.uniform(1_000, 3_000), s, ref, "p2p", origin="US",
                   typology="fan_in", kind="laundering")
    for ref in pick(3):  # fan-out
        t0 = ts_between(late, end_dt - timedelta(days=5))
        for k in range(11):
            add_tx(t0 + timedelta(hours=7 * k), rng.uniform(1_200, 2_800), ref, None, "wire",
                   cp_name=f"Payee {rng.randint(1000, 9999)}", cp_country="US", origin="US", typology="fan_out", kind="laundering")
    for ref in pick(4):  # high-risk jurisdiction exposure
        t0 = ts_between(late, end_dt - timedelta(days=2))
        add_tx(t0, rng.uniform(5_000, 40_000), ref, None, "wire", cp_name="Overseas trading partner",
               cp_country=rng.choice(HIGH_RISK), origin="US", typology="high_risk_jurisdiction", kind="laundering")
    for _ in range(3):  # round-tripping cycles A -> B -> C -> A
        group = pick(3)
        if len(group) < 3:
            break
        a, b, c = group
        t0 = ts_between(late, end_dt - timedelta(days=8))
        amt = rng.uniform(15_000, 30_000)
        for k, (f, t) in enumerate([(a, b), (b, c), (c, a)]):
            add_tx(t0 + timedelta(days=2 * k, hours=rng.randint(1, 6)), amt * rng.uniform(0.93, 1.0), f, t, "wire",
                   origin="US", typology="round_trip", kind="laundering")
    for ref in sorted(dormant_accts):  # dormant reactivation
        t0 = end_dt - timedelta(days=rng.randint(4, 12))
        for k in range(3):
            add_tx(t0 + timedelta(hours=10 * k), rng.uniform(4_000, 12_000), ref, None, "wire",
                   cp_name="Unknown beneficiary", cp_country=rng.choice(["AE", "TR", "PA"]), origin="US",
                   typology="dormant_reactivation", kind="laundering")
    for ref in pick(3):  # repeated round amounts
        t0 = ts_between(late, end_dt - timedelta(days=21))
        for k in range(5):
            add_tx(t0 + timedelta(days=4 * k), float(rng.choice([5_000, 7_000, 10_000])), ref, None, "wire",
                   cp_name="Consulting services", cp_country="US", origin="US", typology="round_amounts", kind="laundering")
    # ---- fraud typologies -----------------------------------------------------------
    for ref in pick(20):  # account takeover: night-time burst abroad, then a large purchase
        t0 = ts_between(late, end_dt - timedelta(days=1), business_hours=False).replace(hour=2, minute=rng.randint(0, 30))
        country = rng.choice(["RO", "NG", "BR", "UA"])
        for k in range(rng.randint(5, 8)):
            add_tx(t0 + timedelta(minutes=6 * k), rng.uniform(1, 25), ref, None, "card", mcc="online_retail",
                   cp_name="Online merchant", origin=country, typology="card_testing", kind="fraud")
        add_tx(t0 + timedelta(minutes=55), rng.uniform(1_500, 4_500), ref, None, "card", mcc="electronics",
               cp_name="Electronics store", origin=country, typology="account_takeover", kind="fraud")
    for ref in pick(12):  # impossible travel
        t0 = ts_between(late, end_dt - timedelta(days=1))
        add_tx(t0, rng.uniform(30, 120), ref, None, "card", mcc="restaurants", origin="US")
        add_tx(t0 + timedelta(minutes=rng.randint(20, 80)), rng.uniform(400, 1_200), ref, None, "card", mcc="travel",
               origin=rng.choice(["TH", "ZA", "PE"]), typology="impossible_travel", kind="fraud")
    for ref in pick(12):  # amount spike to a gambling merchant
        t0 = ts_between(late, end_dt)
        add_tx(t0, rng.uniform(2_500, 9_000), ref, None, "card", mcc="gambling", cp_name="Online casino",
               origin="US", typology="amount_spike", kind="fraud")

    txs.sort(key=lambda t: t["timestamp"])
    return {"customers": customers, "accounts": accounts, "transactions": txs,
            "period": [start_dt.isoformat(), end_dt.isoformat()], "seed": seed}


def generate_market(days: int = 1500, seed: int = 7, end: date | None = None) -> dict:
    """Offline-only synthetic OHLCV (geometric Brownian motion with a common factor)."""
    rng = random.Random(seed)
    spec = {"SYN-EQ1": (0.10, 0.28), "SYN-EQ2": (0.08, 0.22), "SYN-ETF": (0.07, 0.16), "SYN-CRYPTO": (0.15, 0.65)}
    end_d = end or date.today()
    dates, d = [], end_d - timedelta(days=int(days * 1.45))
    while len(dates) < days:
        if d.weekday() < 5:
            dates.append(d)
        d += timedelta(days=1)
    out = {}
    market = [rng.gauss(0, 1) for _ in dates]
    for sym, (mu, sig) in spec.items():
        px, rows = 100.0, []
        for k, dt in enumerate(dates):
            z = 0.6 * market[k] + 0.8 * rng.gauss(0, 1)
            r = (mu - 0.5 * sig * sig) / 252 + sig / math.sqrt(252) * z
            o = px * math.exp(rng.gauss(0, sig / math.sqrt(252) * 0.3))
            px *= math.exp(r)
            hi, lo = max(o, px) * (1 + abs(rng.gauss(0, 0.004))), min(o, px) * (1 - abs(rng.gauss(0, 0.004)))
            rows.append({"date": dt, "open": round(o, 4), "high": round(hi, 4), "low": round(lo, 4), "close": round(px, 4),
                         "adj_close": round(px, 4), "volume": float(int(rng.lognormvariate(14, 0.4)))})
        out[sym] = rows
    return out
