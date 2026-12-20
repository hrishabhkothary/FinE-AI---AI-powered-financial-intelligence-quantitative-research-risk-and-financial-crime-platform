"""Environment-based configuration for FinE AI.

All settings are read from environment variables (optionally loaded from a
local ``.env`` file) *at application-creation time* so that tests and
deployment tooling can override them without import-order side effects.
No secret has a hard-coded production default.
"""
from __future__ import annotations

import os
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
INSTANCE_DIR = BASE_DIR / "instance"

APP_NAME = "FinE AI"
APP_VERSION = "1.0.0"

# Default Anthropic model. Verified against Anthropic's model documentation on
# 2026-12-18; always overridable through ANTHROPIC_MODEL.
DEFAULT_ANTHROPIC_MODEL = "claude-opus-5-5"

# Tickers covered by EODHD's publicly documented "demo" API token
# (https://eodhd.com/financial-apis/api-for-historical-data-and-volumes).
EODHD_DEMO_TICKERS = ("AAPL.US", "TSLA.US", "VTI.US", "AMZN.US", "BTC-USD.CC", "EURUSD.FOREX")


def env_str(name: str, default: str = "") -> str:
    value = os.environ.get(name)
    if value is None or value.strip() == "":
        return default
    return value.strip()


def env_bool(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def env_int(name: str, default: int) -> int:
    try:
        return int(env_str(name, str(default)))
    except ValueError:
        return default


def load_config(config_name: str | None = None, overrides: dict | None = None) -> dict:
    """Build the Flask configuration dictionary for ``config_name``.

    ``config_name`` is one of ``development`` (default), ``testing`` or
    ``production``; when omitted the ``FINE_ENV`` variable decides.
    """
    load_dotenv(BASE_DIR / ".env", override=False)
    name = (config_name or env_str("FINE_ENV", "development")).lower()
    instance_dir = Path(env_str("FINE_INSTANCE_DIR", str(INSTANCE_DIR)))
    default_db = "sqlite:///" + (instance_dir / "fine_ai.db").as_posix()

    cfg: dict = {
        "APP_NAME": APP_NAME,
        "APP_VERSION": APP_VERSION,
        "FINE_ENV": name,
        "SECRET_KEY": env_str("SECRET_KEY"),
        # --- Database -----------------------------------------------------
        "SQLALCHEMY_DATABASE_URI": env_str("DATABASE_URL", default_db),
        "SQLALCHEMY_TRACK_MODIFICATIONS": False,
        "SQLALCHEMY_ENGINE_OPTIONS": {"pool_pre_ping": True},
        # --- Filesystem layout ------------------------------------------------
        "BASE_DIR": str(BASE_DIR),
        "INSTANCE_DIR": str(instance_dir),
        "DATA_DIR": str(BASE_DIR / "data"),
        "REPORT_DIR": str(BASE_DIR / "reports"),
        "UPLOAD_DIR": str(instance_dir / "uploads"),
        "CACHE_DIR": str(instance_dir / "cache"),
        "MODEL_DIR": str(instance_dir / "models"),
        "RAW_DATA_DIR": str(instance_dir / "raw"),
        "LOG_DIR": str(instance_dir / "logs"),
        "DOCS_DIR": str(BASE_DIR / "docs"),
        # --- Web security -------------------------------------------------------
        "MAX_CONTENT_LENGTH": env_int("MAX_UPLOAD_MB", 50) * 1024 * 1024,
        "SESSION_COOKIE_NAME": "fine_session",
        "SESSION_COOKIE_HTTPONLY": True,
        "SESSION_COOKIE_SAMESITE": "Lax",
        "SESSION_COOKIE_SECURE": env_bool("SESSION_COOKIE_SECURE", False),
        "REMEMBER_COOKIE_HTTPONLY": True,
        "REMEMBER_COOKIE_SECURE": env_bool("SESSION_COOKIE_SECURE", False),
        "REMEMBER_COOKIE_DURATION": timedelta(days=1),
        "PERMANENT_SESSION_LIFETIME": timedelta(hours=env_int("SESSION_HOURS", 8)),
        "WTF_CSRF_ENABLED": True,
        "WTF_CSRF_TIME_LIMIT": 8 * 3600,
        "RATELIMIT_ENABLED": env_bool("RATELIMIT_ENABLED", True),
        "LOGIN_MAX_FAILURES": env_int("LOGIN_MAX_FAILURES", 5),
        "LOGIN_LOCK_MINUTES": env_int("LOGIN_LOCK_MINUTES", 15),
        "BEHIND_PROXY": env_bool("BEHIND_PROXY", False),
        "FORCE_HTTPS": env_bool("FORCE_HTTPS", False),
        # --- Anthropic AI Copilot ---------------------------------------------
        "ANTHROPIC_API_KEY": env_str("ANTHROPIC_API_KEY"),
        "ANTHROPIC_MODEL": env_str("ANTHROPIC_MODEL", DEFAULT_ANTHROPIC_MODEL),
        "ANTHROPIC_EFFORT": env_str("ANTHROPIC_EFFORT", "medium"),
        "ANTHROPIC_MAX_TOKENS": env_int("ANTHROPIC_MAX_TOKENS", 16000),
        "ANTHROPIC_FALLBACKS": env_str("ANTHROPIC_FALLBACKS", "default"),
        "ANTHROPIC_TIMEOUT": env_int("ANTHROPIC_TIMEOUT", 180),
        "ANTHROPIC_MAX_TOOL_ROUNDS": env_int("ANTHROPIC_MAX_TOOL_ROUNDS", 8),
        "COPILOT_HISTORY_MESSAGES": env_int("COPILOT_HISTORY_MESSAGES", 12),
        # --- External data providers (all optional) -----------------------------
        "EODHD_API_KEY": env_str("EODHD_API_KEY"),
        "EODHD_USE_DEMO_TOKEN": env_bool("EODHD_USE_DEMO_TOKEN", True),
        "TIINGO_API_KEY": env_str("TIINGO_API_KEY"),
        "ALPHAVANTAGE_API_KEY": env_str("ALPHAVANTAGE_API_KEY"),
        "FRED_API_KEY": env_str("FRED_API_KEY"),
        "SEC_USER_AGENT": env_str("SEC_USER_AGENT", "FinE-AI/1.0 (local research demo)"),
        "MARKET_HISTORY_START": env_str("MARKET_HISTORY_START", "2016-01-01"),
        "HTTP_TIMEOUT": env_int("HTTP_TIMEOUT", 30),
        "HTTP_MAX_RETRIES": env_int("HTTP_MAX_RETRIES", 3),
        "HTTP_CACHE_TTL": env_int("HTTP_CACHE_TTL", 6 * 3600),
        "HTTP_CACHE_MAX_FILES": env_int("HTTP_CACHE_MAX_FILES", 400),
        # --- Ingestion / memory controls -----------------------------------------
        "INGEST_BATCH_SIZE": env_int("INGEST_BATCH_SIZE", 5000),
        "MAX_IMPORT_ROWS": env_int("MAX_IMPORT_ROWS", 2_000_000),
        "ML_MAX_TRAIN_ROWS": env_int("ML_MAX_TRAIN_ROWS", 300_000),
        "DETECTION_BATCH_SIZE": env_int("DETECTION_BATCH_SIZE", 20_000),
        # --- Runtime -------------------------------------------------------------
        "DEMO_MODE": env_bool("DEMO_MODE", True),
        "LOG_LEVEL": env_str("LOG_LEVEL", "INFO"),
        "SERVER_HOST": env_str("SERVER_HOST", "127.0.0.1"),
        "SERVER_PORT": env_int("SERVER_PORT", 5000),
        "WAITRESS_THREADS": env_int("WAITRESS_THREADS", 6),
        "TESTING": False,
        "DEBUG": False,
    }

    if name == "testing":
        cfg.update(
            TESTING=True,
            SECRET_KEY="testing-only-secret-key-not-for-production-use",
            SQLALCHEMY_DATABASE_URI="sqlite://",
            WTF_CSRF_ENABLED=False,
            RATELIMIT_ENABLED=False,
            ANTHROPIC_API_KEY="",
            EODHD_API_KEY="",
            TIINGO_API_KEY="",
            ALPHAVANTAGE_API_KEY="",
            FRED_API_KEY="",
            HTTP_MAX_RETRIES=0,
            DEMO_MODE=True,
        )
    elif name == "production":
        cfg.update(
            DEMO_MODE=env_bool("DEMO_MODE", False),
            SESSION_COOKIE_SECURE=env_bool("SESSION_COOKIE_SECURE", True),
            REMEMBER_COOKIE_SECURE=env_bool("SESSION_COOKIE_SECURE", True),
        )
    if overrides:
        cfg.update(overrides)
    return cfg
