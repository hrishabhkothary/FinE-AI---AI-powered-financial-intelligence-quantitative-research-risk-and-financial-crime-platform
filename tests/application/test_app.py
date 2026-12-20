"""Application-level tests through the Flask test client: startup, auth, RBAC, pages, API contracts."""
import io

import pytest

from app.extensions import db
from app.models import AuditEvent, Role, User
from tests.conftest import PASSWORD, login

PAGES = ["/", "/market", "/quant", "/backtesting", "/portfolio", "/optimization", "/risk", "/predictive", "/fraud", "/aml", "/cases",
         "/copilot", "/data-sources", "/reports", "/settings"]


def test_health_needs_no_auth_and_reveals_no_config(client):
    r = client.get("/api/v1/health")
    assert r.status_code == 200 and r.json["data"]["status"] == "ok"
    assert "SECRET" not in r.get_data(as_text=True)


def test_unauthenticated_access(client):
    assert client.get("/api/v1/portfolios").status_code == 401
    r = client.get("/risk")
    assert r.status_code == 302 and "/login" in r.headers["Location"]


def test_login_logout_and_lockout(app, client):
    with app.app_context():
        r = db.session.query(Role).filter_by(name="viewer").one()
        u = User(username="t_lock", role_id=r.id, active=True)
        u.set_password(PASSWORD)
        db.session.add(u)
        db.session.commit()
    for _ in range(5):
        assert client.post("/login", data={"username": "t_lock", "password": "wrong"}).status_code == 401
    assert client.post("/login", data={"username": "t_lock", "password": PASSWORD}).status_code == 423
    assert client.post("/login", data={"username": "nobody", "password": "x"}).status_code == 401
    assert login(client, "admin").status_code == 302
    assert client.get("/logout").status_code == 405
    assert client.post("/logout").status_code == 302


@pytest.mark.parametrize("path", PAGES)
def test_every_page_renders_for_admin(admin_client, path):
    r = admin_client.get(path)
    assert r.status_code == 200 and b"js/pages/" in r.data and b"csrf-token" in r.data


def test_viewer_rbac_on_pages_and_api(app, client):
    login(client, "viewer")
    assert client.get("/").status_code == 200
    for p in ("/fraud", "/aml", "/cases", "/optimization", "/copilot"):
        assert client.get(p).status_code == 403
    r = client.get("/api/v1/fraud/alerts")
    assert r.status_code == 403 and r.json["error"]["code"] == "forbidden"
    assert client.post("/api/v1/portfolios", json={"name": "x"}).status_code == 403
    with app.app_context():
        assert db.session.query(AuditEvent).filter_by(action="permission_denied", outcome="denied").count() >= 1


def test_api_contracts_validation_pagination_and_errors(admin_client):
    r = admin_client.post("/api/v1/backtests", json={"strategy": "does_not_exist", "symbols": ["SYN-EQ1"]})
    assert r.status_code == 422 and r.json["error"]["code"] == "validation_error"
    assert admin_client.post("/api/v1/backtests", data="{bad json", content_type="application/json").status_code == 400
    r = admin_client.get("/api/v1/aml/customers?per_page=5&page=2")
    assert r.status_code == 200 and r.json["meta"]["per_page"] == 5 and r.json["meta"]["page"] == 2 and len(r.json["data"]) == 5
    assert admin_client.get("/api/v1/aml/customers?page=abc").status_code == 400
    r = admin_client.get("/api/v1/no-such-endpoint")
    assert r.status_code == 404 and "error" in r.json
    assert admin_client.get("/api/v1/market/assets/NOPE/history").status_code == 404


def test_openapi_spec_is_generated_from_routes(admin_client):
    spec = admin_client.get("/api/v1/openapi.json").json["data"]
    assert spec["openapi"].startswith("3.") and "/api/v1/backtests" in spec["paths"]
    assert spec["paths"]["/api/v1/fraud/run"]["post"]["x-required-permission"] == "fraud:write"


def test_end_to_end_api_workflow(admin_client):
    p = admin_client.post("/api/v1/portfolios", json={"name": "API workflow", "portfolio_type": "model", "benchmark": "SYN-ETF"}).json["data"]
    r = admin_client.post(f"/api/v1/portfolios/{p['id']}/trades", json={"symbol": "SYN-EQ1", "side": "BUY", "quantity": 10, "trade_date": "2023-03-01"})
    assert r.status_code == 201
    r = admin_client.post(f"/api/v1/portfolios/{p['id']}/trades", json={"symbol": "SYN-EQ2", "side": "BUY", "quantity": 10, "trade_date": "2023-03-01"})
    assert admin_client.get(f"/api/v1/portfolios/{p['id']}").json["data"]["market_value"] > 0
    assert admin_client.post(f"/api/v1/risk/{p['id']}/compute", json={"simulations": 1000}).status_code == 200
    r = admin_client.post("/api/v1/data/refresh/german_credit", json={})
    assert r.status_code == 202 and r.json["data"]["status"] == "completed"
    r = admin_client.post("/api/v1/reports", json={"type": "portfolio", "format": "pdf", "params": {"portfolio_id": p["id"]}})
    assert r.status_code == 201
    d = admin_client.get(r.json["data"]["download_url"])
    assert d.status_code == 200 and d.data.startswith(b"%PDF")


def test_csv_upload_endpoint(admin_client):
    data = {"file": (io.BytesIO(b"external_id,timestamp,amount\nAPI-1,2026-12-01T10:00:00,10\n"), "t.csv")}
    r = admin_client.post("/api/v1/data/upload/transactions", data=data, content_type="multipart/form-data")
    assert r.status_code == 201 and r.json["data"]["rows_inserted"] == 1
    bad = {"file": (io.BytesIO(b"MZ\x00\x00binary"), "evil.csv")}
    assert admin_client.post("/api/v1/data/upload/transactions", data=bad, content_type="multipart/form-data").status_code == 415
