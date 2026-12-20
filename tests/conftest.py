"""Shared pytest fixtures.

The test database is an in-memory SQLite database populated through the real services with
SMALL, CLEARLY LABELLED SYNTHETIC fixtures (SYN-* prices, synthetic transactions) plus the bundled
UCI German Credit file.  No network access is needed except for tests marked ``live``.
"""
from __future__ import annotations

import io
import json

import pytest
import requests

from app import create_app
from app.extensions import db

PASSWORD = "Test-Password-123!"
ROLES = ["admin", "research_analyst", "risk_analyst", "compliance_analyst", "viewer"]


def pytest_addoption(parser):
    parser.addoption("--live", action="store_true", default=False, help="run tests that call real data providers")


def pytest_collection_modifyitems(config, items):
    if config.getoption("--live"):
        return
    skip = pytest.mark.skip(reason="live provider test - run with --live")
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(scope="session")
def app(tmp_path_factory):
    base = tmp_path_factory.mktemp("fine")
    dirs = {k: str(base / k.lower()) for k in ("UPLOAD_DIR", "CACHE_DIR", "MODEL_DIR", "RAW_DATA_DIR", "LOG_DIR", "REPORT_DIR")}
    application = create_app("testing", overrides={"INSTANCE_DIR": str(base), **dirs})
    with application.app_context():
        from app.models import Role, User
        from app.services import data_service
        from app.services.common import set_setting
        from app.services.reference import seed_reference

        db.create_all()
        seed_reference()
        for role in ROLES:
            r = db.session.query(Role).filter_by(name=role).one()
            u = User(username=f"t_{role}", full_name=role, role_id=r.id, active=True)
            u.set_password(PASSWORD)
            db.session.add(u)
        db.session.commit()
        data_service.load_synthetic_market()
        data_service.generate_synthetic_transactions(n_customers=110, days=90, seed=7)
        data_service.load_german_credit()
        set_setting("benchmark_symbol", "SYN-ETF")
        db.session.commit()
    yield application


@pytest.fixture()
def ctx(app):
    with app.app_context():
        yield app


@pytest.fixture()
def users(ctx):
    from app.models import User

    return {r: db.session.query(User).filter_by(username=f"t_{r}").one() for r in ROLES}


@pytest.fixture()
def client(app):
    return app.test_client()


def login(client, role="admin", password=PASSWORD):
    return client.post("/login", data={"username": f"t_{role}", "password": password})


@pytest.fixture()
def admin_client(client):
    assert login(client, "admin").status_code == 302
    return client


class FakeResponse:
    def __init__(self, status=200, body="", headers=None):
        self.status_code = status
        self._body = body if isinstance(body, (bytes, str)) else json.dumps(body)
        self.headers = headers or {}

    @property
    def text(self):
        return self._body.decode() if isinstance(self._body, bytes) else self._body

    @property
    def content(self):
        return self._body if isinstance(self._body, bytes) else self._body.encode()


class FakeSession:
    """Scripted stand-in for requests.Session: returns queued responses / raises queued exceptions."""

    def __init__(self, script):
        self.script = list(script)
        self.calls = []

    def request(self, method, url, **kw):
        self.calls.append((method, url, kw))
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


@pytest.fixture()
def fake_http():
    from app.integrations.base import HttpClient

    def make(script, retries=2):
        return HttpClient(timeout=5, max_retries=retries, session=FakeSession(script), sleep=lambda s: None)
    return make


TimeoutErr = requests.Timeout
ConnErr = requests.ConnectionError


def csv_file(text: str, name: str = "data.csv"):
    return (io.BytesIO(text.encode()), name)
