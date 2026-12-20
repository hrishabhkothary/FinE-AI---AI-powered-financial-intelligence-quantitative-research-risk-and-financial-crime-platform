"""Streaming CSV importers with validation and data-quality reporting.

Transaction formats:
  * ``fine_standard`` - FinE AI template (see data/README.md)
  * ``ibm_amlworld``  - IBM 'Transactions for Anti Money Laundering' (AMLworld, synthetic; Altman et al., NeurIPS 2023)
  * ``paysim``        - PaySim mobile-money simulator output (synthetic; Lopez-Rojas et al., 2016)
Price format: date, open, high, low, close[, adj_close][, volume]

Rows are parsed one at a time (constant memory) and yielded in batches; bad rows
are counted and sampled in the quality report instead of aborting the import.
"""
from __future__ import annotations

import csv
import hashlib
import io
from datetime import date, datetime, timedelta

TX_FORMATS = ("fine_standard", "ibm_amlworld", "paysim")
PAYSIM_ANCHOR = datetime(2020, 1, 1)  # PaySim 'step' = simulated hour index; the calendar anchor is arbitrary
MAX_EXAMPLES = 20


class ImportFormatError(ValueError):
    pass


class QualityReport:
    def __init__(self, columns: list[str]):
        self.rows_read = self.rows_valid = self.rows_invalid = self.duplicates_in_file = 0
        self.missing = {c: 0 for c in columns}
        self.examples: list[dict] = []
        self.min_date = self.max_date = None
        self.warnings: list[str] = []
        self.outliers = 0

    def invalid(self, row: int, msg: str) -> None:
        self.rows_invalid += 1
        if len(self.examples) < MAX_EXAMPLES:
            self.examples.append({"row": row, "error": msg})

    def seen_date(self, d) -> None:
        if d is None:
            return
        self.min_date = d if self.min_date is None or d < self.min_date else self.min_date
        self.max_date = d if self.max_date is None or d > self.max_date else self.max_date

    def to_dict(self) -> dict:
        return {"rows_read": self.rows_read, "rows_valid": self.rows_valid, "rows_invalid": self.rows_invalid,
                "duplicates_in_file": self.duplicates_in_file,
                "missing_values": {k: v for k, v in self.missing.items() if v},
                "invalid_examples": self.examples, "outliers_flagged": self.outliers,
                "date_range": [str(self.min_date) if self.min_date else None, str(self.max_date) if self.max_date else None],
                "warnings": self.warnings}


def parse_datetime(s: str) -> datetime:
    s = (s or "").strip()
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M", "%Y/%m/%d %H:%M:%S",
                "%Y-%m-%d", "%m/%d/%Y %H:%M", "%m/%d/%Y", "%d/%m/%Y %H:%M"):
        try:
            return datetime.strptime(s[:19] if "T" in s else s, fmt)
        except ValueError:
            continue
    raise ValueError(f"unrecognised timestamp '{s[:30]}'")


def parse_date(s: str) -> date:
    s = (s or "").strip()
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y", "%Y/%m/%d", "%d-%m-%Y", "%Y%m%d"):
        try:
            return datetime.strptime(s[:10], fmt).date()
        except ValueError:
            continue
    raise ValueError(f"unrecognised date '{s[:20]}'")


def _num(s, field, allow_none=False):
    if s is None or str(s).strip() == "":
        if allow_none:
            return None
        raise ValueError(f"missing {field}")
    try:
        v = float(str(s).replace(",", "").strip())
    except ValueError:
        raise ValueError(f"{field} is not numeric ('{str(s)[:20]}')")
    if v != v or v in (float("inf"), float("-inf")):
        raise ValueError(f"{field} is not finite")
    return v


def detect_format(header: list[str]) -> str:
    h = [c.strip().lower() for c in header]
    if "is laundering" in h and "payment format" in h:
        return "ibm_amlworld"
    if "nameorig" in h and "namedest" in h and "step" in h:
        return "paysim"
    if "timestamp" in h and "amount" in h:
        return "fine_standard"
    raise ImportFormatError("Unrecognised transaction CSV header. Expected the FinE AI template, IBM AMLworld or PaySim columns.")


def iter_transactions(stream: io.TextIOBase, fmt: str | None = None, file_tag: str = "", batch_size: int = 5000,
                      max_rows: int = 2_000_000):
    """Yield (batch_of_rows, report) tuples; the final yield carries the complete report."""
    reader = csv.reader(stream)
    try:
        header = next(reader)
    except StopIteration:
        raise ImportFormatError("The file is empty.")
    fmt = fmt or detect_format(header)
    if fmt not in TX_FORMATS:
        raise ImportFormatError(f"Unknown format '{fmt}'.")
    idx = {c.strip().lower(): i for i, c in enumerate(header)}
    report = QualityReport(["timestamp", "amount", "from_account", "to_account"])
    seen: set = set()
    batch: list[dict] = []
    if fmt == "fine_standard":
        for col in ("external_id", "timestamp", "amount"):
            if col not in idx:
                raise ImportFormatError(f"Missing required column '{col}'.")

    def col(row, name):
        i = idx.get(name)
        return row[i].strip() if i is not None and i < len(row) else ""

    for n, row in enumerate(reader, 1):
        if n > max_rows:
            report.warnings.append(f"Stopped after {max_rows:,} rows (MAX_IMPORT_ROWS).")
            break
        report.rows_read += 1
        if not row or all(not c.strip() for c in row):
            report.invalid(n, "empty row")
            continue
        try:
            if fmt == "fine_standard":
                ext = col(row, "external_id")
                if not ext:
                    raise ValueError("missing external_id")
                ts = parse_datetime(col(row, "timestamp"))
                amount = _num(col(row, "amount"), "amount")
                rec = {"external_id": ext[:64], "timestamp": ts, "amount": amount,
                       "from_account": col(row, "from_account") or None, "to_account": col(row, "to_account") or None,
                       "currency": (col(row, "currency") or "USD")[:8], "channel": (col(row, "channel") or None),
                       "merchant_category": col(row, "merchant_category") or None,
                       "counterparty_name": col(row, "counterparty_name") or None,
                       "counterparty_country": (col(row, "counterparty_country") or None),
                       "origin_country": (col(row, "origin_country") or None),
                       "description": col(row, "description")[:255] or None}
                lab = col(row, "label")
                rec["label"] = int(float(lab)) if lab else None
                rec["label_kind"] = (col(row, "label_kind") or ("fraud" if lab else None))
            elif fmt == "ibm_amlworld":
                if len(row) < 11:
                    raise ValueError("expected 11 columns")
                ts = parse_datetime(row[0])
                amount = _num(row[7], "Amount Paid")
                rec = {"external_id": f"{file_tag}-{n}", "timestamp": ts, "amount": amount,
                       "from_account": f"{row[1].strip()}-{row[2].strip()}", "to_account": f"{row[3].strip()}-{row[4].strip()}",
                       "currency": row[8].strip()[:8], "channel": row[9].strip().lower(), "merchant_category": None,
                       "counterparty_name": None, "counterparty_country": None, "origin_country": None, "description": None,
                       "label": int(float(row[10])), "label_kind": "laundering"}
            else:  # paysim
                step = int(float(col(row, "step")))
                ts = PAYSIM_ANCHOR + timedelta(hours=step)
                amount = _num(col(row, "amount"), "amount")
                rec = {"external_id": f"{file_tag}-{n}", "timestamp": ts, "amount": amount,
                       "from_account": col(row, "nameorig") or None, "to_account": col(row, "namedest") or None,
                       "currency": "USD", "channel": col(row, "type").lower(), "merchant_category": None,
                       "counterparty_name": None, "counterparty_country": None, "origin_country": None, "description": None,
                       "label": int(float(col(row, "isfraud") or 0)), "label_kind": "fraud"}
            if rec["amount"] < 0:
                raise ValueError("negative amount")
            if rec["amount"] > 1e11:
                report.outliers += 1
                raise ValueError("amount exceeds plausibility limit (1e11)")
        except (ValueError, IndexError) as exc:
            report.invalid(n, str(exc))
            continue
        for k in ("from_account", "to_account"):
            if not rec.get(k):
                report.missing[k] += 1
        key = rec["external_id"] if fmt == "fine_standard" else hashlib.blake2b(
            "|".join(row).encode(), digest_size=8).digest()
        if key in seen:
            report.duplicates_in_file += 1
            continue
        seen.add(key)
        report.rows_valid += 1
        report.seen_date(rec["timestamp"].date())
        batch.append(rec)
        if len(batch) >= batch_size:
            yield batch, report
            batch = []
    yield batch, report


def iter_prices(stream: io.TextIOBase, max_rows: int = 500_000) -> tuple[list[dict], dict]:
    reader = csv.reader(stream)
    try:
        header = [c.strip().lower() for c in next(reader)]
    except StopIteration:
        raise ImportFormatError("The file is empty.")
    idx = {c: i for i, c in enumerate(header)}
    for colname in ("date", "close"):
        if colname not in idx:
            raise ImportFormatError(f"Missing required column '{colname}'.")
    report = QualityReport(["open", "high", "low", "volume"])
    rows, seen = [], set()
    for n, row in enumerate(reader, 1):
        if n > max_rows:
            report.warnings.append(f"Stopped after {max_rows:,} rows.")
            break
        report.rows_read += 1

        def g(name):
            i = idx.get(name)
            return row[i] if i is not None and i < len(row) else None

        try:
            d = parse_date(g("date"))
            close = _num(g("close"), "close")
            o, h, lo = (_num(g(k), k, True) for k in ("open", "high", "low"))
            adj = _num(g("adj_close") or g("adj close"), "adj_close", True)
            vol = _num(g("volume"), "volume", True)
            if close <= 0 or any(v is not None and v <= 0 for v in (o, h, lo)):
                raise ValueError("prices must be positive")
            if h is not None and lo is not None and h < lo:
                raise ValueError("high is below low")
            if h is not None and (close > h * 1.0001 or (o is not None and o > h * 1.0001)):
                raise ValueError("open/close above high")
            if lo is not None and (close < lo * 0.9999 or (o is not None and o < lo * 0.9999)):
                raise ValueError("open/close below low")
            if vol is not None and vol < 0:
                raise ValueError("negative volume")
        except ValueError as exc:
            report.invalid(n, str(exc))
            continue
        for k, v in (("open", o), ("high", h), ("low", lo), ("volume", vol)):
            if v is None:
                report.missing[k] += 1
        if d in seen:
            report.duplicates_in_file += 1
            continue
        seen.add(d)
        report.rows_valid += 1
        report.seen_date(d)
        rows.append({"date": d, "open": o, "high": h, "low": lo, "close": close, "adj_close": adj or close, "volume": vol})
    rows.sort(key=lambda r: r["date"])
    for a, b in zip(rows[:-1], rows[1:]):  # flag implausible jumps without discarding them
        if abs(b["close"] / a["close"] - 1) > 0.5:
            report.outliers += 1
    if report.outliers:
        report.warnings.append(f"{report.outliers} day-over-day moves above 50% - check for unadjusted splits.")
    return rows, report.to_dict()
