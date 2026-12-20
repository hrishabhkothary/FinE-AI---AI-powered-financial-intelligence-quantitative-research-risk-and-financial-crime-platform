"""Copilot tool loop with a scripted fake Anthropic client (mocked - no network), and database migrations."""
import json
from types import SimpleNamespace as NS

import pytest

from app.extensions import db
from app.services import copilot_service, copilot_tools
from app.utilities.http import ApiError


def block_text(t):
    return NS(type="text", text=t)


def block_tool(i, name, inp):
    return NS(type="tool_use", id=i, name=name, input=inp)


def response(stop, content):
    return NS(stop_reason=stop, content=content, model="claude-opus-5-5",
              usage=NS(input_tokens=120, output_tokens=40, cache_read_input_tokens=0, cache_creation_input_tokens=0))


class FakeMessages:
    def __init__(self, script, log):
        self.script, self.log = script, log

    def create(self, **kw):
        self.log.append(kw)
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class FakeClient:
    def __init__(self, script):
        self.calls = []
        self.messages = FakeMessages(script, self.calls)
        self.beta = NS(messages=self.messages)


def test_tool_loop_executes_allowlisted_tools_and_cites_sources(ctx, users):
    client = FakeClient([response("tool_use", [NS(type="thinking", thinking=""), block_tool("tu1", "get_market_snapshot", {"symbols": ["SYN-ETF"]})]),
                         response("end_turn", [block_text("**Answer** SYN-ETF data retrieved. (/market)")])])
    out = copilot_service.chat(users["admin"], "What is SYN-ETF doing?", client=client)
    assert out["answer"].startswith("**Answer**") and out["tool_calls"][0]["ok"] is True
    assert out["citations"] and out["citations"][0]["page"] == "/market"
    second = client.calls[1]
    assert second["betas"] == ["server-side-fallback-2026-07-01"] and second["fallbacks"] == "default"
    tool_result = second["messages"][-1]["content"][0]
    assert tool_result["type"] == "tool_result" and tool_result["tool_use_id"] == "tu1"
    assert json.loads(tool_result["content"])["data"][0]["data_nature"] == "synthetic"
    assert "thinking" in [getattr(b, "type", "") for b in second["messages"][-2]["content"]]  # assistant turn echoed unchanged
    conv = copilot_service.get_conversation(out["conversation_id"], users["admin"])
    assert [m["role"] for m in conv["messages"]] == ["user", "assistant"] and conv["messages"][1]["usage"]["api_calls"] == 2


def test_refusal_and_error_mapping(ctx, users):
    import anthropic
    import httpx2

    out = copilot_service.chat(users["admin"], "hello", client=FakeClient([response("refusal", [])]))
    assert "declined" in out["answer"]
    req = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    err = anthropic.RateLimitError("rate limited", response=httpx2.Response(429, request=req), body=None)
    with pytest.raises(ApiError) as e:
        copilot_service.chat(users["admin"], "hello", client=FakeClient([err]))
    assert e.value.status == 429 and "rate limit" in e.value.message
    with pytest.raises(ApiError) as e:
        copilot_service.chat(users["admin"], "hello", client=FakeClient([anthropic.APIConnectionError(request=req)]))
    assert e.value.code == "copilot_network"


def test_not_configured_and_input_validation(ctx, users):
    with pytest.raises(ApiError) as e:
        copilot_service.chat(users["admin"], "hi")
    assert e.value.status == 503 and "ANTHROPIC_API_KEY" in e.value.message
    with pytest.raises(ApiError):
        copilot_service.chat(users["admin"], "x" * 5000, client=FakeClient([]))


def test_tool_allowlist_and_permissions(ctx, users):
    assert copilot_tools.execute("run_sql", {"q": "drop table users"}, users["admin"])["ok"] is False
    denied = copilot_tools.execute("get_fraud_alerts", {}, users["viewer"])
    assert denied["ok"] is False and "fraud:read" in denied["error"]
    names = {t["name"] for t in copilot_tools.definitions_for(users["research_analyst"])}
    assert "get_market_snapshot" in names and "get_aml_alerts" not in names
    kb = copilot_tools.execute("search_knowledge_base", {"query": "Value at Risk expected shortfall"}, users["admin"])
    assert kb["ok"] and all("<untrusted_document" in h["content"] for h in kb["data"])


def test_migrations_upgrade_downgrade_and_match_models(tmp_path):
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext
    from flask_migrate import downgrade, upgrade

    from app import create_app

    dirs = {k: str(tmp_path / k.lower()) for k in ("UPLOAD_DIR", "CACHE_DIR", "MODEL_DIR", "RAW_DATA_DIR", "LOG_DIR", "REPORT_DIR")}
    app2 = create_app("testing", overrides={"SQLALCHEMY_DATABASE_URI": "sqlite:///" + (tmp_path / "m.db").as_posix(),
                                            "INSTANCE_DIR": str(tmp_path), **dirs})
    with app2.app_context():
        upgrade()
        with db.engine.connect() as conn:
            diff = compare_metadata(MigrationContext.configure(conn), db.metadata)
        assert diff == [], f"models and migrations differ: {diff}"
        downgrade(revision="base")
        upgrade()
        with db.engine.connect() as conn:
            assert "transactions" in db.inspect(conn).get_table_names()
