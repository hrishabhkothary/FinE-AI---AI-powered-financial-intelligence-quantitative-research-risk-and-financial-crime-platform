"""Blueprint registration and the navigation model shared by all templates."""
from __future__ import annotations

from flask import Flask, current_app
from flask_login import current_user

NAV = [
    ("Overview", [("executive", "Executive Overview", "pages.executive", "market:read", "grid")]),
    ("Markets & Research", [
        ("market", "Market Intelligence", "pages.market", "market:read", "globe"),
        ("quant", "Quant Research", "pages.quant", "market:read", "sigma"),
        ("backtesting", "Strategy Backtesting", "pages.backtesting", "market:read", "rewind"),
    ]),
    ("Portfolio & Risk", [
        ("portfolio", "Portfolio Management", "pages.portfolio", "portfolio:read", "briefcase"),
        ("optimization", "Portfolio Optimization", "pages.optimization", "research:run", "target"),
        ("risk", "Risk Analytics", "pages.risk", "risk:read", "shield"),
    ]),
    ("Intelligence", [
        ("predictive", "Predictive Intelligence", "pages.predictive", "ml:read", "cpu"),
        ("copilot", "AI Copilot", "pages.copilot", "copilot:use", "chat"),
    ]),
    ("Financial Crime", [
        ("fraud", "Fraud Detection", "pages.fraud", "fraud:read", "alert"),
        ("aml", "AML Monitoring", "pages.aml", "aml:read", "network"),
        ("cases", "Investigation Cases", "pages.cases", "cases:read", "folder"),
    ]),
    ("Platform", [
        ("data", "Data Sources", "pages.data_sources", "data:read", "database"),
        ("reports", "Reports & Exports", "pages.reports", "market:read", "file"),
        ("settings", "Settings & Administration", "pages.settings", "market:read", "gear"),
    ]),
]


def register_routes(app: Flask) -> None:
    from .api import api_bp
    from .auth import auth_bp
    from .pages import pages_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(pages_bp)
    app.register_blueprint(api_bp, url_prefix="/api/v1")

    @app.context_processor
    def inject_globals():
        nav = []
        if current_user.is_authenticated:
            for group, items in NAV:
                allowed = [i for i in items if current_user.has_permission(i[3])]
                if allowed:
                    nav.append((group, allowed))
        cfg = current_app.config
        from ..security.rbac import permissions_for

        perms = " ".join(permissions_for(current_user.role_name)) if current_user.is_authenticated else ""
        return {"APP_NAME": cfg["APP_NAME"], "APP_VERSION": cfg["APP_VERSION"], "NAV": nav, "PERMS": perms,
                "DEMO_MODE": cfg["DEMO_MODE"], "COPILOT_CONFIGURED": bool(cfg["ANTHROPIC_API_KEY"]),
                "can": (lambda p: current_user.is_authenticated and current_user.has_permission(p))}
