"""Build the distributable ZIP of FinE AI from an allowlist of project files.

Never packaged: .venv, instance/ (database, logs, models, uploads, credentials), .env, caches, __pycache__,
generated reports, downloaded datasets. Before writing, every text file is scanned for secrets: the SECRET_KEY and
API keys found in the local .env, demo passwords from instance/DEMO_CREDENTIALS.txt, common key patterns, and any
extra strings passed with --forbid (for example personal details). The build stops if anything is found.

Usage (from the FinE_AI folder):
    .venv\\Scripts\\python.exe scripts\\packaging\\make_release.py --out <folder> [--forbid TEXT ...]
"""
from __future__ import annotations

import argparse
import hashlib
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOP = "FinE_AI"

ROOT_FILES = ["README.md", "QUICKSTART.md", "SECURITY.md", "DATA_SOURCES.md", "API_DOCUMENTATION.md", "CHANGELOG.md",
              "LICENSE", ".env.example", ".gitignore", ".coveragerc", "pytest.ini", "requirements-core.txt",
              "requirements-ml.txt", "requirements-dev.txt", "requirements-production.txt", "setup.bat", "setup.ps1",
              "run.bat", "run.ps1", "verify.bat", "manage.py", "serve.py", "wsgi.py"]
DIRS = ["app", "migrations", "tests", "scripts", "data", "docs"]
EXTRA = ["reports/.gitkeep"]
SKIP_DIRS = {"__pycache__", ".pytest_cache", ".venv", "instance", "raw", "cache"}
SKIP_SUFFIX = {".pyc", ".pyo", ".db", ".db-wal", ".db-shm", ".sqlite3", ".log", ".part"}
TEXT_SUFFIX = {".py", ".md", ".txt", ".json", ".html", ".js", ".css", ".bat", ".ps1", ".ini", ".example", ".csv",
               ".svg", ".mako", ".cfg", ".toml", ".doc", ".data", ""}
KEY_PATTERNS = [re.compile(p) for p in (r"sk-ant-[A-Za-z0-9_\-]{20,}", r"AKIA[0-9A-Z]{16}", r"ghp_[A-Za-z0-9]{30,}",
                                        r"-----BEGIN (?:RSA |EC )?PRIVATE KEY-----")]


def collect() -> list[Path]:
    files = [ROOT / f for f in ROOT_FILES + EXTRA]
    missing = [str(f.relative_to(ROOT)) for f in files if not f.exists()]
    if missing:
        raise SystemExit(f"Missing required files: {', '.join(missing)}")
    for d in DIRS:
        for p in sorted((ROOT / d).rglob("*")):
            rel = p.relative_to(ROOT)
            if p.is_dir() or any(part in SKIP_DIRS for part in rel.parts) or p.suffix.lower() in SKIP_SUFFIX:
                continue
            if rel.parts[0] == "data" and len(rel.parts) > 1 and rel.parts[1] in ("raw", "processed"):
                continue
            files.append(p)
    return sorted(set(files))


def secrets_to_forbid(extra: list[str]) -> list[str]:
    values = [e for e in extra if e]
    env = ROOT / ".env"
    if env.exists():
        for ln in env.read_text(encoding="utf-8", errors="replace").splitlines():
            if "=" in ln and not ln.lstrip().startswith("#"):
                k, v = ln.split("=", 1)
                v = v.strip().strip('"').strip("'")
                if (k.strip().endswith(("_KEY", "SECRET", "TOKEN", "PASSWORD")) or k.strip() == "SECRET_KEY") and len(v) >= 12:
                    values.append(v)
    cred = ROOT / "instance" / "DEMO_CREDENTIALS.txt"
    if cred.exists():
        values += re.findall(r"password=(\S+)", cred.read_text(encoding="utf-8"))
    return values


def scan(files: list[Path], forbidden: list[str]) -> list[str]:
    problems = []
    for f in files:
        if f.suffix.lower() not in TEXT_SUFFIX:
            continue
        text = f.read_text(encoding="utf-8", errors="replace")
        rel = f.relative_to(ROOT).as_posix()
        for value in forbidden:
            if value in text:
                problems.append(f"{rel}: contains a forbidden value ({value[:3]}...)")
        for pat in KEY_PATTERNS:
            if pat.search(text):
                problems.append(f"{rel}: matches key pattern {pat.pattern[:20]}")
    return problems


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, help="folder for FinE_AI_Complete_Project.zip")
    ap.add_argument("--forbid", nargs="*", default=[], help="extra strings that must not appear in any packaged file")
    args = ap.parse_args()
    files = collect()
    for required in ("docs/FinE_AI_Documentation.pdf", "docs/FinE_AI_Interview_Pack.pdf", "data/DATASET_MANIFEST.json"):
        if ROOT / required not in files:
            raise SystemExit(f"{required} is missing - build the documentation first.")
    problems = scan(files, secrets_to_forbid(args.forbid))
    if problems:
        print("Packaging stopped - possible secrets or personal data found:")
        print("\n".join("  " + p for p in problems))
        return 1
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    zpath = out / "FinE_AI_Complete_Project.zip"
    total = 0
    with zipfile.ZipFile(zpath, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f in files:
            arc = f"{TOP}/{f.relative_to(ROOT).as_posix()}"
            z.write(f, arc)
            total += f.stat().st_size
    with zipfile.ZipFile(zpath) as z:
        bad = z.testzip()
        names = z.namelist()
    if bad:
        raise SystemExit(f"ZIP integrity check failed at {bad}")
    digest = hashlib.sha256(zpath.read_bytes()).hexdigest()
    print(f"Wrote {zpath} - {len(names)} files, {total / 1e6:.1f} MB uncompressed, {zpath.stat().st_size / 1e6:.1f} MB zipped")
    print(f"SHA-256 {digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
