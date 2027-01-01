"""Evidence placed in the prompt must fit the context window without losing totals."""
import copy

from aka.evidence import estimate_tokens, fit_evidence, list_totals
from aka.graph_tool import GraphTool


def test_small_evidence_is_unchanged():
    text, notes = fit_evidence({"sql_result": {"rows": [{"id": "APP-001"}], "evidence_ids": ["APP-001"]}}, 1000)
    assert notes == []
    assert "evidence_ids" in text


def test_large_graph_evidence_fits_and_keeps_total():
    evidence = {"downstream_impact": GraphTool().downstream_impact("APP-001")}
    original = copy.deepcopy(evidence)
    text, _ = fit_evidence(evidence, 6500)
    assert estimate_tokens(text) <= 6500
    assert '"total_impacted_dependents":145' in text
    assert "dependency_edges" not in text
    assert evidence == original  # audit log and scoring still see the full evidence


def test_cut_list_keeps_top_items_and_reports_total():
    rows = [{"id": f"APP-{i:03d}", "dependent_ids": [f"APP-{j:03d}" for j in range(40)]} for i in range(100)]
    text, notes = fit_evidence({"lifecycle_risk": {"risk_ranking": rows}}, 1500)
    assert estimate_tokens(text) <= 1500
    assert '"id":"APP-000"' in text and '"id":"APP-099"' not in text
    assert '"dependent_ids_total":40' in text
    assert len(notes) == 1 and notes[0].endswith("of 100")


def test_list_totals_reports_long_lists_and_distinct_ids():
    rows = [{"id": f"APP-{i // 2:03d}", "tech": i} for i in range(30)]
    evidence = {"sql_result": {"rows": rows, "evidence_ids": ["APP-000"] * 30}}
    assert list_totals(evidence, 20) == ["rows has 30 records covering 15 distinct IDs"]
    assert list_totals(evidence, 30) == []
