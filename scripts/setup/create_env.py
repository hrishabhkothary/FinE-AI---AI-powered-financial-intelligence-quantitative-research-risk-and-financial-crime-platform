"""Create the local .env file from .env.example with a freshly generated SECRET_KEY.

Standard library only (runs before the application is importable). Never overwrites an existing .env;
if .env exists but has no SECRET_KEY, one is appended.
"""
from __future__ import annotations

import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main() -> int:
    env, example = ROOT / ".env", ROOT / ".env.example"
    key = secrets.token_hex(32)
    if env.exists():
        text = env.read_text(encoding="utf-8")
        lines = [ln for ln in text.splitlines() if ln.strip().startswith("SECRET_KEY=")]
        current = lines[0].split("=", 1)[1].strip() if lines else ""
        # a key is kept only if it is long enough and not the placeholder copied from .env.example
        if len(current) >= 32 and current != "change-me-run-setup":
            print("[OK] .env already exists (left unchanged).")
            return 0
        if lines:
            text = text.replace(lines[0], f"SECRET_KEY={key}", 1)
        else:
            text += f"\nSECRET_KEY={key}\n"
        env.write_text(text, encoding="utf-8")
        print("[OK] Set a new random SECRET_KEY in the existing .env file (other settings left unchanged).")
        return 0
    if not example.exists():
        print("[ERROR] .env.example is missing - the project folder looks incomplete.")
        return 1
    text = example.read_text(encoding="utf-8").replace("SECRET_KEY=change-me-run-setup", f"SECRET_KEY={key}", 1)
    env.write_text(text, encoding="utf-8")
    print("[OK] Created .env with a new random SECRET_KEY (keep this file private).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
