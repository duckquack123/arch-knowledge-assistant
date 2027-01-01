"""Checks that make LLM answers complete and consistently cited."""
from aka.answer_checks import cite_ids, collapse_rows, complete_short_list, fix_mismatched_ids
from aka.graph_tool import GraphTool
from aka.pipeline import asks_direct_only, pipeline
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


def test_wrong_id_beside_a_name_is_corrected():
    apps = [{"id": "APP-001", "name": "Core"}, {"id": "APP-002", "name": "Ledger"}, {"id": "APP-003", "name": "Ledger 12"},
            {"id": "APP-004", "name": "Twin"}, {"id": "APP-005", "name": "Twin"}]
    evidence = {"sql_result": {"rows": apps}}
    for given, expected in {
        "- [APP-001] Ledger": "- [APP-002] Ledger",
        "- [APP-002] Ledger 12": "- [APP-003] Ledger 12",
        "- **Ledger** ([APP-001])": "- **Ledger** ([APP-002])",
        "- [APP-002] Ledger": "- [APP-002] Ledger",
        "- [APP-001] depends on Ledger": "- [APP-001] depends on Ledger",
        "- [APP-001] Twin": "- [APP-001] Twin",  # two applications share the name
    }.items():
        assert fix_mismatched_ids(given, evidence) == expected


def test_direct_only_questions():
    assert asks_direct_only("What does X depend on directly?")
    assert not asks_direct_only("What does X directly or indirectly need?")
    assert not asks_direct_only("What does X depend on?")


def test_failed_query_is_retried_and_not_reported_as_missing_data(monkeypatch):
    from aka.answer import AnswerSynthesizer
    from aka.sql_tool import SQLTool

    tool, replies = SQLTool(), iter(["SELECT nope FROM applications", "SELECT id FROM applications LIMIT 2"])
    monkeypatch.setattr(tool, "generate_sql", lambda **kwargs: next(replies))
    assert len(tool.execute_sql("q")["rows"]) == 2
    monkeypatch.setattr(tool, "generate_sql", lambda **kwargs: "SELECT nope FROM applications")
    failed = tool.execute_sql("q")
    assert failed["status"] == "error"
    answer = AnswerSynthesizer().synthesize_answer("q", "sql", {"sql_result": failed})
    assert "query failed" in answer and "could not find" not in answer


def test_technology_status_lists_go_to_sql_and_policy_questions_do_not():
    import json
    import re
    from pathlib import Path

    from aka.datasets import SYNTHETIC

    def matches(question):
        return bool(re.search(SYNTHETIC.sql_pattern, question, re.I))

    assert matches("List technologies with status Deprecated")
    assert matches("Which technologies are currently marked as Prohibited?")
    assert not matches("Which technologies are currently prohibited by our standards?")
    assert not matches("Which relational database versions are approved and which are prohibited?")
    for line in Path("eval/questions.jsonl").read_text().splitlines():
        item = json.loads(line)
        assert not matches(item["question"]) or item["expected_route"] == "sql", item["question"]


def test_retire_filter_needs_a_question_about_retiring(monkeypatch):
    from aka.router import RouterOutput, ToolCall

    seen = []
    decision = RouterOutput(route="graph", reasoning_summary="x", tools=[ToolCall(name="lifecycle_risk", args={"status": "Retire"})])
    monkeypatch.setattr(pipeline.router, "route_query", lambda question: decision)
    monkeypatch.setattr(pipeline.graph_tool, "lifecycle_risk", lambda role, status: seen.append(status) or {})
    monkeypatch.setattr(pipeline.synthesizer, "synthesize_answer", lambda *a, **k: "ok")
    pipeline.process("Which applications are near end-of-life with critical dependents?")
    pipeline.process("Which retiring applications have dependents?")
    assert seen == [None, "Retire"]
