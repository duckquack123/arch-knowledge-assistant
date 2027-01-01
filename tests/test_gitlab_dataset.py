"""The real GitLab dataset: faithful to the snapshot, and honest about what it lacks."""
import json

import pytest

from aka.datasets import get_pipeline
from aka.gitlab import SNAPSHOT_PATH
from aka.router import RouterOutput, ToolCall

SNAPSHOT = json.loads(SNAPSHOT_PATH.read_text())


@pytest.fixture
def gitlab():
    return get_pipeline("gitlab")


def route(monkeypatch, pipeline, name, tool=None, **args):
    tools = [ToolCall(name=tool, args=args)] if tool else []
    monkeypatch.setattr(pipeline.router, "route_query",
                        lambda q: RouterOutput(route=name, tools=tools, reasoning_summary="t"))


def test_graph_matches_the_snapshot_exactly(gitlab):
    tool = gitlab.graph_tool
    slug = {i: m["slug"] for i, m in tool.app_metadata.items()}
    assert {(slug[a], slug[b]) for a, b in tool.graph.edges} == {(d["source"], d["target"]) for d in SNAPSHOT["dependencies"]}
    assert sum(m["in_catalog"] for m in tool.app_metadata.values()) == len(SNAPSHOT["services"])


def test_names_resolve_by_slug_display_name_and_whole_words(gitlab):
    def resolve(text):
        return gitlab.graph_tool.resolve_app(text)["app_name"]

    assert resolve("consul") == "Consul"
    assert resolve("Container Registry") == "Container Registry"
    assert resolve("what if web-pages fails") == gitlab.graph_tool.app_metadata[
        gitlab.graph_tool.name_to_id["web-pages"]]["name"]
    assert gitlab.graph_tool.resolve_app("zzqx nonexistent thing")["status"] == "not_found"


def test_no_declared_dependents_is_an_answer_with_a_caveat(monkeypatch, gitlab):
    route(monkeypatch, gitlab, "graph", "downstream_impact", app="plantuml")
    res = gitlab.process("What breaks if PlantUML fails?")
    assert res["refusal_flag"] is False
    assert "No service is declared to depend" in res["answer"] and "undeclared" in res["answer"]


@pytest.mark.parametrize("name,tool", [("not_recorded", None), ("graph", "lifecycle_risk"), ("rag", None), ("hybrid", None)])
def test_unrecorded_information_is_declined(monkeypatch, gitlab, name, tool):
    route(monkeypatch, gitlab, name, tool)
    res = gitlab.process("Which services retire next year?")
    assert res["route"] == "not_recorded" and res["refusal_flag"] and "does not record" in res["answer"]


def test_sql_cannot_reach_tables_of_the_other_dataset(gitlab):
    assert gitlab.sql_tool.execute_sql("SELECT id FROM applications", is_direct_sql=True)["rows"] == []
    assert len(gitlab.sql_tool.execute_sql("SELECT id FROM services", is_direct_sql=True)["rows"]) > 190


def test_fact_check():
    from eval.run_eval import check_facts

    q = {"category": "graph", "expected_facts": ["36"], "expected_evidence_ids": []}
    assert check_facts(q, "36 services are affected", [], False)
    assert not check_facts(q, "136 services", [], False) and not check_facts(q, "SVC-036", [], False)
    q = {"category": "sql", "expected_facts": [], "exact_ids": True, "expected_evidence_ids": ["SVC-001", "SVC-002"],
         "allowed_extra_ids": ["SVC-002"]}
    assert check_facts(q, "", ["SVC-001"], False)
    assert not check_facts(q, "", ["SVC-001", "SVC-009"], False)
    assert check_facts({"category": "unanswerable_oos", "expected_facts": []}, "", [], True)


def test_criticality_and_retirement_are_declined_before_the_llm(monkeypatch, gitlab):
    def fail(question):
        raise AssertionError("router should not be called")

    monkeypatch.setattr(gitlab.router, "route_query", fail)
    for question in ("Which services are Tier 2?", "Which services are mission-critical?", "When does Gitaly retire?"):
        assert gitlab.process(question)["route"] == "not_recorded"


def test_service_names_do_not_trigger_the_not_recorded_rule(gitlab):
    import re

    for service in SNAPSHOT["services"]:
        for label in (service["slug"], service["name"], service["owner_team"]):
            assert not re.search(gitlab.profile.not_recorded_pattern, label, re.I), label
