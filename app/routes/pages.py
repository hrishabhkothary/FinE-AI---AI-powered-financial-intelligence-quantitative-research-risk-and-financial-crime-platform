"""Server-rendered page shells. Data is loaded by page scripts from the /api/v1 endpoints."""
from __future__ import annotations

from flask import Blueprint, current_app, render_template, send_from_directory

from ..security.guards import page_permission

pages_bp = Blueprint("pages", __name__)

PAGES = {
    "executive": ("/", "market:read", "Executive Overview", "Unified view of markets, portfolio, risk, models and financial crime"),
    "market": ("/market", "market:read", "Market Intelligence", "Prices, indicators, macro-economic and company data"),
    "quant": ("/quant", "market:read", "Quant Research", "Technical indicators, signal scanner and factor snapshot"),
    "backtesting": ("/backtesting", "market:read", "Strategy Backtesting", "Event-driven backtests with costs, slippage and stops"),
    "portfolio": ("/portfolio", "portfolio:read", "Portfolio Management", "Holdings, P&L, allocation and paper trading"),
    "optimization": ("/optimization", "research:run", "Portfolio Optimization", "Constrained allocation and efficient frontier"),
    "risk": ("/risk", "risk:read", "Risk Analytics", "VaR, Expected Shortfall, stress testing and credit risk"),
    "predictive": ("/predictive", "ml:read", "Predictive Intelligence", "Model training, validation, registry and monitoring"),
    "fraud": ("/fraud", "fraud:read", "Fraud Detection", "Transaction scoring, explainable alerts and review"),
    "aml": ("/aml", "aml:read", "AML Monitoring", "Typology rules, entity risk and sanctions screening"),
    "cases": ("/cases", "cases:read", "Investigation Cases", "Case management with a full audit trail"),
    "copilot": ("/copilot", "copilot:use", "AI Copilot", "Data-grounded assistant powered by the Anthropic API"),
    "data_sources": ("/data-sources", "data:read", "Data Sources", "Registry, provenance, health, ingestion and uploads"),
    "reports": ("/reports", "market:read", "Reports & Exports", "PDF, CSV and JSON reports"),
    "settings": ("/settings", "market:read", "Settings & Administration", "Configuration, users, roles and audit log"),
}


def _make(name: str, perm: str, title: str, subtitle: str):
    @page_permission(perm)
    def view():
        return render_template(f"pages/{name}.html", page=name, title=title, subtitle=subtitle)

    view.__name__ = name
    return view


for _name, (_path, _perm, _title, _sub) in PAGES.items():
    pages_bp.add_url_rule(_path, _name, _make(_name, _perm, _title, _sub))


@pages_bp.route("/favicon.ico")
def favicon():
    return send_from_directory(current_app.static_folder, "favicon.svg", mimetype="image/svg+xml", max_age=86400)
