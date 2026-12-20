"""WSGI entry point for production servers (Waitress on Windows, Gunicorn on Linux).

    waitress-serve --listen=127.0.0.1:5000 wsgi:app
    gunicorn -w 3 -b 127.0.0.1:5000 wsgi:app        (Linux only)
"""
from app import create_app

app = create_app()
