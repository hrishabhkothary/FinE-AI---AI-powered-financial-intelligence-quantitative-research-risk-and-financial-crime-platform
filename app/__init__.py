"""FinE AI - application factory."""
from __future__ import annotations

import os
from pathlib import Path as _Path

from dotenv import load_dotenv as _load_dotenv

# Memory protection for 8 GB machines: OpenBLAS / OpenMP / MKL otherwise size their buffers and thread pools
# for every logical CPU when NumPy or scikit-learn load, which can exhaust RAM. Set before any numeric import.
# Values in the environment or in .env win (load_config reads .env again later, also without overriding).
_load_dotenv(_Path(__file__).resolve().parent.parent / ".env", override=False)
for _var in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_var, "2")

import json
import logging
import secrets
import sqlite3
from logging.handlers import RotatingFileHandler
from pathlib import Path

from flask import Flask, jsonify, redirect, render_template, request, url_for
from flask_wtf.csrf import CSRFError
from sqlalchemy import event
from sqlalchemy.engine import Engine
from werkzeug.exceptions import HTTPException

from .config import BASE_DIR, load_config
from .extensions import csrf, db, login_manager, migrate
from .security.guards import RedactingFilter, apply_security_headers
from .utilities.http import ApiError, FineJSONProvider, _clean_floats


@event.listens_for(Engine, "connect")
def _sqlite_pragmas(dbapi_conn, _record):
    if isinstance(dbapi_conn, sqlite3.Connection):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA busy_timeout=30000")
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA synchronous=NORMAL")
        cur.close()


def _json_default(o):
    if hasattr(o, "isoformat"):
        return o.isoformat()
    if isinstance(o, (set, tuple, range)):
        return list(o)
    return str(o)


def _json_dumps(obj) -> str:
    """JSON column serializer: ISO dates, no NaN (stored as null)."""
    return json.dumps(_clean_floats(obj), default=_json_default)


def _configure_logging(app: Flask) -> None:
    level = getattr(logging, str(app.config["LOG_LEVEL"]).upper(), logging.INFO)
    redactor = RedactingFilter()
    root = logging.getLogger()
    root.setLevel(level)
    if not app.config["TESTING"] and not any(isinstance(h, RotatingFileHandler) for h in root.handlers):
        log_dir = Path(app.config["LOG_DIR"])
        log_dir.mkdir(parents=True, exist_ok=True)
        fh = RotatingFileHandler(log_dir / "fine_ai.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
        fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s"))
        root.addHandler(fh)
    for h in root.handlers + app.logger.handlers:
        if not any(isinstance(f, RedactingFilter) for f in h.filters):
            h.addFilter(redactor)
    logging.getLogger("werkzeug").setLevel(logging.WARNING)


def create_app(config_name: str | None = None, overrides: dict | None = None) -> Flask:
    cfg = load_config(config_name, overrides)
    app = Flask(__name__, instance_path=cfg["INSTANCE_DIR"], static_folder="static", template_folder="templates")
    app.config.update(cfg)
    app.json = FineJSONProvider(app)
    engine_opts = {**cfg["SQLALCHEMY_ENGINE_OPTIONS"], "json_serializer": _json_dumps}
    if cfg["SQLALCHEMY_DATABASE_URI"].startswith("sqlite"):
        engine_opts["connect_args"] = {"timeout": 30}
    app.config["SQLALCHEMY_ENGINE_OPTIONS"] = engine_opts

    if not app.config["SECRET_KEY"]:
        if cfg["FINE_ENV"] == "production":
            raise RuntimeError("SECRET_KEY must be set in production (see .env.example).")
        app.config["SECRET_KEY"] = secrets.token_hex(32)
        app.logger.warning("SECRET_KEY not set - using a temporary key (sessions reset on restart). Run setup to create .env.")
    for key in ("INSTANCE_DIR", "UPLOAD_DIR", "CACHE_DIR", "MODEL_DIR", "RAW_DATA_DIR", "LOG_DIR", "REPORT_DIR"):
        Path(app.config[key]).mkdir(parents=True, exist_ok=True)
    _configure_logging(app)

    db.init_app(app)
    migrate.init_app(app, db, directory=str(BASE_DIR / "migrations"), render_as_batch=True, compare_type=True)
    login_manager.init_app(app)
    login_manager.login_view = "auth.login"
    login_manager.session_protection = "strong"
    csrf.init_app(app)
    if app.config["BEHIND_PROXY"]:
        from werkzeug.middleware.proxy_fix import ProxyFix

        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    from . import models  # noqa: F401  (register tables)
    from .models import User

    @login_manager.user_loader
    def load_user(uid):
        u = db.session.get(User, int(uid))
        return u if u and u.active else None

    @login_manager.unauthorized_handler
    def unauthorized():
        if request.path.startswith("/api/"):
            return jsonify({"error": {"code": "unauthenticated", "message": "Login required."}}), 401
        return redirect(url_for("auth.login", next=request.full_path if request.method == "GET" else None))

    from .routes import register_routes

    register_routes(app)
    app.after_request(apply_security_headers)

    @app.before_request
    def _https_redirect():
        if app.config["FORCE_HTTPS"] and not request.is_secure and not app.config["TESTING"]:
            return redirect(request.url.replace("http://", "https://", 1), code=301)

    @app.errorhandler(ApiError)
    def _api_error(exc: ApiError):
        body = {"error": {"code": exc.code, "message": exc.message}}
        if exc.details:
            body["error"]["details"] = exc.details
        if request.path.startswith("/api/"):
            return jsonify(body), exc.status
        return render_template("error.html", code=exc.status, message=exc.message), exc.status

    @app.errorhandler(CSRFError)
    def _csrf_error(exc):
        if request.path.startswith("/api/"):
            return jsonify({"error": {"code": "csrf_failed", "message": "Missing or invalid CSRF token. Reload the page."}}), 400
        return render_template("error.html", code=400, message="Your session form token expired. Please reload and try again."), 400

    @app.errorhandler(HTTPException)
    def _http_error(exc: HTTPException):
        if request.path.startswith("/api/"):
            return jsonify({"error": {"code": exc.name.lower().replace(" ", "_"), "message": exc.description}}), exc.code
        return render_template("error.html", code=exc.code, message=exc.description), exc.code

    @app.errorhandler(Exception)
    def _unhandled(exc):
        if isinstance(exc, HTTPException):
            return _http_error(exc)
        app.logger.exception("Unhandled error on %s", request.path)
        db.session.rollback()
        msg = "An internal error occurred. It has been logged; please retry or contact the administrator."
        if request.path.startswith("/api/"):
            return jsonify({"error": {"code": "internal_error", "message": msg}}), 500
        return render_template("error.html", code=500, message=msg), 500

    from .cli import register_cli

    register_cli(app)
    return app
