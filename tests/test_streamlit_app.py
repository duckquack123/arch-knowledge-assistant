"""UI-level role separation, which the benchmark does not cover."""
from pathlib import Path

import pytest

pytest.importorskip("streamlit.testing.v1")
from streamlit.testing.v1 import AppTest

from aka.datasets import get_pipeline

APP = str(Path(__file__).resolve().parent.parent / "app" / "streamlit_app.py")
SECRET = "jane.roe@bank.internal"


def test_architect_answers_are_hidden_after_switching_role(monkeypatch):
    monkeypatch.setattr(get_pipeline("synthetic"), "process", lambda q, role: {
        "answer": f"Owner: {SECRET}", "route": "sql", "latency_ms": 1, "evidence_ids": ["APP-001"], "evidence": {},
    })
    app = AppTest.from_file(APP, default_timeout=60).run()
    app.chat_input[0].set_value("Who owns APP-001?").run()
    assert not app.exception
    assert any(SECRET in m.value for m in app.markdown)

    app.sidebar.selectbox[1].set_value("viewer").run()
    assert not app.exception
    assert not any(SECRET in m.value for m in app.markdown)

    app.sidebar.selectbox[1].set_value("architect").run()
    assert any(SECRET in m.value for m in app.markdown)


def test_gitlab_dataset_is_labelled_real_and_keeps_its_own_history(monkeypatch):
    monkeypatch.setattr(get_pipeline("synthetic"), "process", lambda q, role: {
        "answer": SECRET, "route": "sql", "latency_ms": 1, "evidence_ids": [], "evidence": {},
    })
    app = AppTest.from_file(APP, default_timeout=60).run()
    app.chat_input[0].set_value("hello").run()
    app.sidebar.selectbox[0].set_value("gitlab").run()
    assert not app.exception
    assert any("REAL PUBLIC DATA" in i.value for i in app.info) and not app.warning
    assert not any(SECRET in m.value for m in app.markdown)


def test_every_view_opens_and_only_architects_see_the_audit_log():
    app = AppTest.from_file(APP, default_timeout=60).run()
    for dataset in ("synthetic", "gitlab"):
        app.sidebar.selectbox[0].set_value(dataset).run()
        for view in ("Overview", "Audit log", "Assistant"):
            app.session_state["view"] = view
            app.run()
            assert not app.exception, (dataset, view)
    app.session_state["view"] = "Audit log"
    app.sidebar.selectbox[1].set_value("viewer").run()
    assert "Only the architect role" in app.error[0].value and not app.dataframe


def test_example_question_is_asked_when_clicked(monkeypatch):
    asked = []
    monkeypatch.setattr(get_pipeline("synthetic"), "process", lambda q, role: asked.append(q) or {
        "answer": "See [APP-001]", "route": "sql", "latency_ms": 1, "evidence_ids": ["APP-001"], "evidence": {},
    })
    app = AppTest.from_file(APP, default_timeout=60).run()
    next(b for b in app.button if "Core Payment Gateway" in b.label).click().run()
    assert not app.exception and len(asked) == 1
    assert any(":blue-badge[APP-001]" in m.value for m in app.markdown)
