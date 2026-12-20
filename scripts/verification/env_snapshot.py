"""Record the environment used for a verification run (Python, OS, CPU, RAM, key package versions) as JSON.

Usage:  .venv\\Scripts\\python.exe scripts\\verification\\env_snapshot.py [--out environment.json]
Read-only: it changes nothing on the system.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import sys
from datetime import datetime
from importlib import metadata

PACKAGES = ["Flask", "SQLAlchemy", "Flask-SQLAlchemy", "alembic", "Flask-Migrate", "Flask-Login", "Flask-WTF",
            "Werkzeug", "waitress", "requests", "reportlab", "anthropic", "numpy", "scipy", "scikit-learn", "joblib",
            "pytest", "coverage"]


def cpu_name() -> str:
    if sys.platform == "win32":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
                return str(winreg.QueryValueEx(k, "ProcessorNameString")[0]).strip()
        except OSError:
            pass
    return platform.processor() or "unknown"


def memory_gb() -> tuple[float | None, float | None]:
    if sys.platform == "win32":
        import ctypes

        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        s = MEMORYSTATUSEX()
        s.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s)):
            return round(s.ullTotalPhys / 2**30, 2), round(s.ullAvailPhys / 2**30, 2)
    return None, None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    total, free = memory_gb()
    versions = {}
    for p in PACKAGES:
        try:
            versions[p] = metadata.version(p)
        except metadata.PackageNotFoundError:
            versions[p] = "not installed"
    info = {"measured_at": datetime.now().strftime("%Y-%m-%d %H:%M"), "python": platform.python_version(),
            "python_build": f"{platform.python_implementation()} {platform.architecture()[0]}",
            "os": f"{platform.system()} {platform.release()} (build {platform.version()})", "cpu": cpu_name(),
            "logical_cpus": os.cpu_count(), "ram_gb": total, "ram_free_gb_at_start": free,
            "venv": sys.prefix != sys.base_prefix, "packages": versions}
    text = json.dumps(info, indent=2)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text)
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
