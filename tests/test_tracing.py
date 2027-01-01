"""LangSmith tracing is opt-in, and masks owner data before anything is sent."""
import json

from aka import tracing


def test_redact_masks_owner_data_everywhere():
    row = {"id": "APP-001", "owner_name": "Jane Roe", "owner_email": "jane.roe@bank.internal"}
    payload = {"rows": [row], "messages": [{"content": json.dumps(row)}], "answer": "Mail jane.roe@bank.internal"}
    out = json.dumps(tracing.redact(payload))
    assert "Jane Roe" not in out
    assert "jane.roe" not in out
    assert "APP-001" in out


def test_disabled_tracing_leaves_functions_untouched(monkeypatch):
    monkeypatch.setattr(tracing, "_client", None)

    def fn():
        return 1

    assert tracing.traceable("x")(fn) is fn
    assert tracing.wrap_llm_client(fn) is fn


def test_tracing_needs_an_api_key(monkeypatch):
    monkeypatch.setattr(tracing.settings, "langsmith_tracing", True)
    monkeypatch.setattr(tracing.settings, "langsmith_api_key", "")
    assert tracing._create_client() is None
