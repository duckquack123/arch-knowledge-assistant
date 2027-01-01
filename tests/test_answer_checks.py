"""Checks that make LLM answers complete and consistently cited."""
from aka.answer_checks import cite_ids, collapse_rows, complete_short_list
from aka.graph_tool import GraphTool
from aka.pipeline import pipeline
from aka.standards import uncheckable_clauses

ROWS = [{"id": "TECH-007", "name": "Python 3.11"}, {"id": "TECH-042", "name": "Docker"}]


def test_only_known_ids_are_cited():
    text = "**APP-001**: uses [TECH-001] and APP-999 under EOL-1.4."
    assert cite_ids(text, {"APP-001", "TECH-001", "EOL-1.4"}) == (
        "**[APP-001]**: uses [TECH-001] and APP-999 under [EOL-1.4]."
    )


def test_short_list_with_a_missing_row_is_rewritten():
    evidence = {"sql_result": {"rows": ROWS}}
    fixed = complete_short_list("q", "Only [TECH-042] Docker.", evidence, 20)
    assert "[TECH-007] Python 3.11" in fixed and "[TECH-042] Docker" in fixed
    assert complete_short_list("q", "TECH-007 and TECH-042", evidence, 20) is None


def test_rewritten_list_does_not_show_masked_fields():
    evidence = {"sql_result": {"rows": [{**r, "criticality": "[REDACTED]"} for r in ROWS]}}
    assert "REDACTED" not in complete_short_list("q", "", evidence, 20)


def test_rows_repeating_an_id_are_merged():
    rows = collapse_rows([{"id": "APP-001", "tech": "a"}, {"id": "APP-001", "tech": "b"}, {"id": "APP-002", "tech": "a"}])
    assert rows == [{"id": "APP-001", "tech": ["a", "b"]}, {"id": "APP-002", "tech": "a"}]


def test_uncheckable_clause_names_no_violators(monkeypatch):
    from aka.router import RouterOutput

    assert uncheckable_clauses("Who violates MON-1.1?") == ["MON-1.1"]
    assert uncheckable_clauses("Who violates EOL-1.4?") == []
    clause = {"clause_id": "MON-1.1", "clause_title": "Tracing", "body": "Must trace.", "document_title": "d"}
    monkeypatch.setattr(pipeline.router, "route_query",
                        lambda q: RouterOutput(route="hybrid", tools=[], reasoning_summary="t"))
    monkeypatch.setattr(pipeline.rag_tool, "search_standards", lambda q, top_k: {"clauses": [clause]})
    res = pipeline.process("Find applications that violate MON-1.1")
    assert "[MON-1.1]" in res["answer"] and "cannot be determined" in res["answer"]
    assert "APP-" not in res["answer"]


def test_retiring_applications_without_dependents_are_included():
    tool = GraphTool()
    retiring = {i for i, m in tool.app_metadata.items() if m["lifecycle_status"] == "Retire"}
    assert {r["app_id"] for r in tool.lifecycle_risk(status="Retire")["risk_ranking"]} == retiring


def test_short_dependency_list_is_completed():
    impact = {"root_app_id": "APP-009", "root_app_name": "Ledger",
              "impacted_applications": [{"id": "APP-001", "name": "A"}, {"id": "APP-002", "name": "B"}]}
    fixed = complete_short_list("q", "Only [APP-001].", {"downstream_impact": impact}, 20)
    assert fixed.startswith("If [APP-009] Ledger fails, 2 are affected:") and "[APP-002] B" in fixed
