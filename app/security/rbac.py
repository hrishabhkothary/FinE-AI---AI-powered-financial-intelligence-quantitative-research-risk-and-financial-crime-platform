"""Role-based access control: roles, permissions and the role -> permission matrix."""
from __future__ import annotations

PERMISSIONS = {
    "market:read": "View dashboards, market, macro and company data",
    "data:read": "View the data-source registry and ingestion history",
    "data:ingest": "Run data refreshes, downloads and CSV imports",
    "research:run": "Run indicators, scans, backtests and optimisations",
    "portfolio:read": "View portfolios",
    "portfolio:write": "Create portfolios and record trades / paper trades",
    "risk:read": "View risk analytics and stored risk reports",
    "risk:run": "Run VaR, stress tests and credit-risk models",
    "ml:read": "View models, metrics and predictions",
    "ml:train": "Train and manage predictive models",
    "fraud:read": "View fraud alerts",
    "fraud:write": "Run fraud detection and disposition alerts",
    "aml:read": "View AML alerts, customer risk profiles and screening",
    "aml:write": "Run AML monitoring and screening, disposition alerts",
    "cases:read": "View investigation cases",
    "cases:write": "Create and work investigation cases",
    "copilot:use": "Use the AI Copilot",
    "reports:generate": "Generate and download reports",
    "admin:manage": "Manage users, roles and settings; view the audit log",
}

ROLES = [
    ("admin", "Administrator", "Full access including user management, settings and the audit log."),
    ("research_analyst", "Research Analyst", "Markets, quant research, backtesting, portfolios and models."),
    ("risk_analyst", "Risk Analyst", "Portfolios, market and credit risk, stress testing and models."),
    ("compliance_analyst", "Compliance Analyst", "Fraud, AML, sanctions screening and investigation cases."),
    ("viewer", "Read-only Viewer", "Read-only access to market, portfolio, risk and model information."),
]

_BASE_READ = {"market:read", "data:read", "portfolio:read", "risk:read", "ml:read"}
ROLE_PERMISSIONS = {
    "admin": set(PERMISSIONS),
    "research_analyst": _BASE_READ | {"research:run", "portfolio:write", "ml:train", "copilot:use", "reports:generate"},
    "risk_analyst": _BASE_READ | {"research:run", "portfolio:write", "risk:run", "ml:train", "copilot:use",
                                  "reports:generate"},
    "compliance_analyst": {"market:read", "data:read", "ml:read", "fraud:read", "fraud:write", "aml:read", "aml:write",
                           "cases:read", "cases:write", "copilot:use", "reports:generate"},
    "viewer": set(_BASE_READ),
}


def role_has_permission(role: str, permission: str) -> bool:
    return permission in ROLE_PERMISSIONS.get(role, set())


def permissions_for(role: str) -> list[str]:
    return sorted(ROLE_PERMISSIONS.get(role, set()))
