"""Start FinE AI with Waitress (production-grade, pure-Python WSGI server that runs natively on Windows)."""
from __future__ import annotations

import logging
import sys
import threading
import webbrowser

from app import create_app


def main() -> int:
    try:
        from waitress import serve
    except ImportError:
        print("Waitress is not installed. Run setup.bat first.")
        return 1
    app = create_app()
    host, port = app.config["SERVER_HOST"], app.config["SERVER_PORT"]
    logging.getLogger("waitress").setLevel(logging.INFO)
    print("=" * 66)
    print(f"  FinE AI {app.config['APP_VERSION']} is starting")
    print(f"  Open your browser at:  http://{'127.0.0.1' if host in ('0.0.0.0', '127.0.0.1') else host}:{port}")
    print("  Demo login details:    instance\\DEMO_CREDENTIALS.txt")
    print("  Stop the server:       press Ctrl + C in this window")
    print("=" * 66)
    if "--open-browser" in sys.argv:
        threading.Timer(2.5, webbrowser.open, args=(f"http://127.0.0.1:{port}/login",)).start()
    try:
        serve(app, host=host, port=port, threads=app.config["WAITRESS_THREADS"], channel_timeout=300,
              ident="FinE-AI")
    except OSError as exc:
        print(f"\nCould not start the server on {host}:{port}: {exc}")
        print("Another program may be using the port. Set SERVER_PORT=5050 in .env and try again.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
