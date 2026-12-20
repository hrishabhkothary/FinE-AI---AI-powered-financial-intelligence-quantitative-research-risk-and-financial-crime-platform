"""Public research datasets: UCI German Credit (bundled) and ULB credit-card fraud (OpenML download).

ULB / OpenML 1597 "creditcard": 284,807 European card transactions from two days
in September 2013 (492 frauds).  Features V1..V28 are PCA components released by
the authors; 'Time' is seconds elapsed since the first transaction, 'Amount' the
transaction amount, 'Class' 1 = fraud.  OpenML lists the licence as "Public".
Cite: Dal Pozzolo, Caelen, Johnson, Bontempi, "Calibrating Probability with
Undersampling for Unbalanced Classification", IEEE CIDM 2015.
The file (~151 MB) is downloaded on request and is never bundled.
"""
from __future__ import annotations

import io
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

from ..base import HttpClient, InvalidResponse

UCI_GERMAN_URL = "https://archive.ics.uci.edu/static/public/144/statlog+german+credit+data.zip"
GERMAN_SHA256 = "b21f3d81db8071257d5ff1deaeba1fd4303b62712e6fcc9715c7a86202cb5871"

OPENML_CREDITCARD_URL = "https://openml.org/data/v1/download/1673544/creditcard.arff"
OPENML_CREDITCARD_MD5 = "178bcf9bb1f31a3dfe12d0e577884add"
CREDITCARD_FILE = "openml_1597_creditcard.arff"
# The data set only provides elapsed seconds; this calendar anchor is an ASSUMPTION used for display.
ULB_TIME_ANCHOR = datetime(2013, 9, 1, 0, 0, 0)
ULB_FEATURES = [f"V{i}" for i in range(1, 29)]


def load_german_text(data_dir: str, client: HttpClient | None = None) -> tuple[str, str]:
    """Return (text, provenance). Uses the bundled copy; downloads from UCI if it is missing."""
    bundled = Path(data_dir) / "demo" / "uci_german_credit" / "german.data"
    if bundled.exists():
        return bundled.read_text(encoding="ascii"), "bundled copy (data/demo/uci_german_credit, CC BY 4.0)"
    if client is None:
        raise InvalidResponse("Bundled German Credit file missing and no HTTP client supplied", "uci")
    raw, _ = client.request(UCI_GERMAN_URL, expect="bytes", provider="uci")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        info = z.getinfo("german.data")
        if info.file_size > 5_000_000:
            raise InvalidResponse("Unexpectedly large german.data member", "uci")
        return z.read(info).decode("ascii"), "downloaded from UCI Machine Learning Repository"


def ensure_creditcard_file(client: HttpClient, raw_dir: str, progress=None) -> dict:
    dest = Path(raw_dir) / CREDITCARD_FILE
    if dest.exists() and dest.stat().st_size > 100_000_000:
        return {"path": str(dest), "bytes": dest.stat().st_size, "downloaded": False}
    info = client.download(OPENML_CREDITCARD_URL, dest, provider="openml", expected_md5=OPENML_CREDITCARD_MD5,
                           progress=progress)
    info["downloaded"] = True
    return info


def iter_creditcard_rows(path: str, limit: int | None = None):
    """Stream rows from the ARFF file without loading it into memory."""
    in_data = False
    count = 0
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            s = line.strip()
            if not s or s.startswith("%"):
                continue
            if not in_data:
                if s.lower().startswith("@data"):
                    in_data = True
                continue
            parts = [p.strip().strip("'\"") for p in s.split(",")]
            if len(parts) != 31:
                yield {"_error": f"expected 31 fields, got {len(parts)}", "_raw": s[:80]}
                continue
            try:
                vals = [float(p) for p in parts[:30]]
                label = int(float(parts[30]))
            except ValueError:
                yield {"_error": "non-numeric field", "_raw": s[:80]}
                continue
            count += 1
            yield {"row": count, "Time": vals[0], "features": vals[1:29], "Amount": vals[29], "Class": label}
            if limit and count >= limit:
                return


def ulb_timestamp(seconds: float) -> datetime:
    return ULB_TIME_ANCHOR + timedelta(seconds=seconds)
