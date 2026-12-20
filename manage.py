"""FinE AI management entry point.

Usage (inside the project folder, with the virtual environment's python):
    python manage.py setup            # database + reference data + demo users + data + demo pipeline
    python manage.py refresh-data     # refresh market / macro / SEC / OFAC data
    python manage.py load-creditcard  # optional: 284,807-row ULB fraud dataset (151 MB download)
    python manage.py verify           # installation self-check
    python manage.py --help           # all commands
"""
from __future__ import annotations

import sys

from app import create_app
from app.cli import fine_cli


def main() -> None:
    app = create_app()
    with app.app_context():
        fine_cli.main(args=sys.argv[1:], prog_name="manage.py", standalone_mode=True)


if __name__ == "__main__":
    main()
