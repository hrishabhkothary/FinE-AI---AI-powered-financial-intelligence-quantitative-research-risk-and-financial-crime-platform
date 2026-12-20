"""Generate DATA_SOURCES.md and data/DATASET_MANIFEST.json from the source registry in app/services/reference.py.

Usage (from the FinE_AI folder):
    .venv\\Scripts\\python.exe docs\\build\\build_data_docs.py
Reads only code and the bundled files under data/demo; nothing is downloaded.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

NATURE = {"genuine_public": "Genuine public data", "licensed_external": "Licensed - needs your own key",
          "synthetic": "SYNTHETIC (generated, labelled)", "user_provided": "User-provided"}

HEADER = """# Data Sources

Generated from the source registry (`app/services/reference.py`) by `docs/build/build_data_docs.py`. The same
registry is shown, with live health checks and record counts, on the **Data Sources** page.

## Principles

- **Genuine data first.** Every module runs on genuine public data wherever it legally exists. Synthetic data is used only
  where real data cannot be published (customer-level transactions) or for offline tests and fallback, and is always
  labelled SYNTHETIC in the database, the interface, exports and Copilot answers.
- **Licences respected.** Only data whose licence permits redistribution is bundled: the UCI German Credit data
  (CC BY 4.0, with attribution, in `data/demo/`). Everything else is fetched at runtime from the official source and is
  never placed in the distributable package.
- **No circumvention.** Sources that block automated access are not scraped (Stooq began serving a bot challenge
  during the build and was dropped).
- **End-of-day, not real-time.** Market data is daily; pages show the provider, the as-of date and retrieval time.
- **No invented values.** If a value is unavailable, the interface and the Copilot say so.

## Registry
"""

FOOTER = """
## Bundled files

See `data/DATASET_MANIFEST.json` for checksums. `data/demo/uci_german_credit/ATTRIBUTION.md` gives the required citation:
Hofmann, H. (1994). Statlog (German Credit Data) [Dataset]. UCI Machine Learning Repository. https://doi.org/10.24432/C5NC77

## Not bundled, loaded on request

- **ULB credit-card fraud (OpenML 1597).** `python manage.py load-creditcard` downloads the 151 MB ARFF file from OpenML,
  verifies its MD5 checksum and ingests it in batches. Cite: Dal Pozzolo, Caelen, Johnson and Bontempi, "Calibrating
  Probability with Undersampling for Unbalanced Classification", IEEE CIDM 2015.
- **IBM AMLworld and PaySim (Kaggle).** Download them yourself under Kaggle's terms and import them on the Data Sources
  page (formats `ibm_amlworld` and `paysim`). Both are SYNTHETIC research datasets and are labelled as such.

## Your own data

Upload prices (`date, open, high, low, close, adj_close, volume`) or transactions (template in
`app/static/templates/transactions_template.csv`). You are responsible for the rights to data you upload. Every import
produces a data-quality report (rows read, valid, inserted, duplicates, invalid with reasons).
"""


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def main() -> int:
    from app.services.reference import DATA_SOURCES

    lines = [HEADER]
    for s in DATA_SOURCES:
        lines.append(f"\n### {s['name']}\n")
        rows = [("Provider", s.get("provider")), ("Nature", NATURE.get(s.get("data_nature"), s.get("data_nature"))),
                ("What it provides", s.get("description")), ("Official page", s.get("url") or "-"),
                ("Licence / terms", s.get("license")), ("Access", s.get("access_method")),
                ("Credentials", f"`{s['key_env_var']}` in `.env`" + (" (required)" if s.get("requires_key") else " (optional)")
                 if s.get("key_env_var") else "none"),
                ("Refresh", s.get("refresh_frequency")), ("Coverage", s.get("coverage")), ("Size", s.get("dataset_size")),
                ("Limitations", s.get("limitations")), ("Attribution", s.get("attribution"))]
        lines.append("| Field | Value |")
        lines.append("|---|---|")
        for k, v in rows:
            if v:
                lines.append(f"| {k} | {str(v).replace('|', '/')} |")
    lines.append(FOOTER)
    (ROOT / "DATA_SOURCES.md").write_text("\n".join(lines), encoding="utf-8")

    bundled = []
    for f in sorted((ROOT / "data").rglob("*")):
        if f.is_file() and f.name not in ("DATASET_MANIFEST.json", ".gitkeep") and f.relative_to(ROOT).as_posix() != "data/README.md":
            bundled.append({"path": f.relative_to(ROOT).as_posix(), "bytes": f.stat().st_size, "sha256": sha256(f)})
    manifest = {
        "description": "Datasets shipped with or loadable by FinE AI. Only files listed under 'bundled' are inside the package.",
        "bundled": bundled,
        "bundled_licence": {"data/demo/uci_german_credit": "CC BY 4.0 - Hofmann (1994), UCI ML Repository, doi:10.24432/C5NC77"},
        "loaded_at_runtime": [{"key": s["key"], "name": s["name"], "nature": s["data_nature"], "url": s.get("url") or None,
                               "licence": s.get("license"), "access": s.get("access_method")}
                              for s in DATA_SOURCES if s["key"] != "uci_german_credit"],
        "never_bundled_reason": "Provider terms do not grant redistribution rights, or the data is generated locally.",
    }
    (ROOT / "data" / "DATASET_MANIFEST.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Wrote DATA_SOURCES.md ({len(DATA_SOURCES)} sources) and data/DATASET_MANIFEST.json ({len(bundled)} bundled files)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
