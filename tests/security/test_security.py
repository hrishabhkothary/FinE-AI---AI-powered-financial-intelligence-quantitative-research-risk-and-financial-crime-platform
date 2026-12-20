"""Security tests: CSRF, headers, cookies, redirects, traversal, injection, rate limits, uploads, secrets, hashing."""
import io
import logging
import re

import pytest

from app.extensions import db
from app.models import ReportArtifact, User
from app.security.guards import RedactingFilter, limiter, redact
from tests.conftest import login


@pytest.fixture()
def toggled(app):
    saved = dict(app.config)
    yield app.config
    app.config.update(saved)
    limiter.reset()


def test_csrf_enforced_on_state_changing_requests(app, client, toggled):
    login(client, "admin")
    toggled["WTF_CSRF_ENABLED"] = True
    r = client.post("/api/v1/portfolios", json={"name": "csrf test"})
    assert r.status_code == 400 and r.json["error"]["code"] == "csrf_failed"
    token = re.search(rb'name="csrf-token" content="([^"]+)"', client.get("/").data).group(1).decode()
    r = client.post("/api/v1/portfolios", json={"name": "csrf test"}, headers={"X-CSRFToken": token})
    assert r.status_code == 201


def test_security_headers_and_cookie_flags(client):
    r = login(client, "admin")
    cookie = r.headers.get("Set-Cookie", "")
    assert "HttpOnly" in cookie and "SameSite=Lax" in cookie
    h = client.get("/").headers
    csp = h["Content-Security-Policy"]
    script_src = next(p for p in csp.split(";") if p.strip().startswith("script-src"))
    assert "'unsafe-inline'" not in script_src and "frame-ancestors 'none'" in csp
    assert h["X-Frame-Options"] == "DENY" and h["X-Content-Type-Options"] == "nosniff" and h["Referrer-Policy"] == "same-origin"
    assert client.get("/api/v1/me").headers["Cache-Control"] == "no-store"


def test_open_redirect_blocked(client):
    r = client.post("/login?next=https://evil.example/phish", data={"username": "t_admin", "password": "Test-Password-123!"})
    assert r.status_code == 302 and r.headers["Location"] in ("/", "http://localhost/")


def test_report_download_path_traversal_blocked(app, admin_client):
    with app.app_context():
        a = ReportArtifact(report_type="executive", title="x", file_format="pdf", file_name="../../app/config.py")
        db.session.add(a)
        db.session.commit()
        aid = a.id
    assert admin_client.get(f"/api/v1/reports/{aid}/download").status_code == 404


def test_sql_injection_strings_are_inert(app, admin_client):
    for q in ("' OR 1=1 --", "x'; DROP TABLE users; --", "%' UNION SELECT password_hash FROM users --"):
        r = admin_client.get("/api/v1/aml/customers", query_string={"q": q})
        assert r.status_code == 200 and r.json["data"] == []
        assert admin_client.get("/api/v1/screening/watchlist", query_string={"q": q}).status_code == 200
    with app.app_context():
        assert db.session.query(User).count() >= 5


def test_rate_limiting_returns_429(app, admin_client, toggled):
    toggled["RATELIMIT_ENABLED"] = True
    limiter.reset()
    codes = [admin_client.post("/api/v1/copilot/chat", json={"message": "hi"}).status_code for _ in range(22)]
    assert codes[0] == 503 and codes[-1] == 429
    r = admin_client.post("/api/v1/copilot/chat", json={"message": "hi"})
    assert r.headers.get("Retry-After")


def test_upload_size_limit(app, admin_client, toggled):
    toggled["MAX_CONTENT_LENGTH"] = 200
    data = {"file": (io.BytesIO(b"x" * 5000), "big.csv")}
    assert admin_client.post("/api/v1/data/upload/transactions", data=data, content_type="multipart/form-data").status_code == 413


def test_secrets_never_returned_or_logged(app, admin_client, toggled):
    # an obviously fake key in the Anthropic format, assembled at runtime so no key-shaped literal is distributed
    secret = "-".join(["sk", "ant", "api03", "SUPERSECRETVALUE1234567890"])
    toggled["ANTHROPIC_API_KEY"] = secret
    for url in ("/api/v1/admin/system", "/api/v1/copilot/status", "/settings", "/copilot"):
        assert secret not in admin_client.get(url).get_data(as_text=True)
    assert "SUPERSECRET" not in redact(f"calling with x-api-key: {secret} and api_key={secret}")
    rec = logging.LogRecord("t", logging.INFO, __file__, 1, "key %s", (secret,), None)
    RedactingFilter().filter(rec)
    assert "SUPERSECRET" not in rec.getMessage()


def test_passwords_are_hashed_with_scrypt(app):
    with app.app_context():
        u = db.session.query(User).filter_by(username="t_admin").one()
        assert u.password_hash.startswith("scrypt:") and "Test-Password" not in u.password_hash


def test_weak_passwords_rejected(admin_client):
    r = admin_client.post("/api/v1/admin/users", json={"username": "weakling", "role": "viewer", "password": "password"})
    assert r.status_code == 422 and r.json["error"]["code"] == "weak_password"
    r = admin_client.post("/api/v1/admin/users", json={"username": "strongling", "role": "viewer"})
    assert r.status_code == 201 and len(r.json["data"]["initial_password"]) >= 12


def test_admin_cannot_lock_themselves_out(app, admin_client):
    with app.app_context():
        uid = db.session.query(User).filter_by(username="t_admin").one().id
    assert admin_client.patch(f"/api/v1/admin/users/{uid}", json={"active": False}).status_code == 409
    assert admin_client.patch(f"/api/v1/admin/users/{uid}", json={"role": "viewer"}).status_code == 409
