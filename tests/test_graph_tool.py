"""Tests for GraphTool on both a synthetic known graph and repository graph."""
import networkx as nx
import pytest
from aka.graph_tool import GraphTool


class MockTinyGraphTool(GraphTool):
    """Subclass GraphTool to test algorithms on a tiny, known, deterministic graph."""
    def __init__(self):
        self.graph = nx.DiGraph()
        self.app_metadata = {
            "APP-A": {"id": "APP-A", "name": "Service Alpha", "criticality": "Tier 1", "lifecycle_status": "Adopt", "hosting": "on_prem", "business_unit": "Retail"},
            "APP-B": {"id": "APP-B", "name": "Service Beta", "criticality": "Tier 2", "lifecycle_status": "Hold", "hosting": "private_cloud", "business_unit": "Corporate"},
            "APP-C": {"id": "APP-C", "name": "Database Gamma", "criticality": "Tier 1", "lifecycle_status": "Retire", "hosting": "on_prem", "business_unit": "Finance", "end_of_life_date": "2026-12-31"},
        }
        self.name_to_id = {meta["name"].lower(): aid for aid, meta in self.app_metadata.items()}
        for aid, meta in self.app_metadata.items():
            self.graph.add_node(aid, **meta)

        # A depends on B; B depends on C
        # source_app_id DEPENDS ON target_app_id
        self.graph.add_edge("APP-A", "APP-B", dependency_type="api", data_classification="Internal")
        self.graph.add_edge("APP-B", "APP-C", dependency_type="database", data_classification="Restricted")


def test_tiny_graph_downstream_impact():
    gt = MockTinyGraphTool()
    # If C fails, B and A depend on C, so both are impacted!
    res = gt.downstream_impact("APP-C")
    assert res["root_app_id"] == "APP-C"
    assert res["total_impacted_dependents"] == 2
    impacted_ids = {a["id"] for a in res["impacted_applications"]}
    assert impacted_ids == {"APP-A", "APP-B"}


def test_tiny_graph_upstream_dependencies():
    gt = MockTinyGraphTool()
    # Systems that A depends on = B and C
    res = gt.upstream_dependencies("APP-A")
    assert res["app_id"] == "APP-A"
    assert res["total_upstream_dependencies"] == 2
    dep_ids = {a["id"] for a in res["upstream_applications"]}
    assert dep_ids == {"APP-B", "APP-C"}


def test_tiny_graph_shortest_path():
    gt = MockTinyGraphTool()
    res = gt.shortest_dependency_path("APP-A", "APP-C")
    assert res["path_length"] == 2
    assert res["evidence_ids"] == ["APP-A", "APP-B", "APP-C"]


def test_fuzzy_resolution_and_ambiguity():
    gt = GraphTool()
    # Exact ID match
    res_id = gt.resolve_app("APP-001")
    assert res_id["status"] == "resolved"
    assert res_id["app_id"] == "APP-001"

    # Exact Name match
    res_name = gt.resolve_app("Core Payment Gateway")
    assert res_name["status"] == "resolved"
    assert res_name["app_id"] == "APP-001"

    # Ambiguity match on variant
    res_ambig = gt.resolve_app("Payments Gateway")
    assert res_ambig["status"] == "ambiguous"
    assert len(res_ambig["candidates"]) > 1

    # Completely unknown app
    res_unknown = gt.resolve_app("NonExistentAlienService9999")
    assert res_unknown["status"] == "not_found"


def test_lifecycle_risk_viewer_masking():
    gt = GraphTool()
    # Architect sees criticality tiers
    res_arch = gt.lifecycle_risk(role="architect")
    assert "app_criticality" in res_arch["risk_ranking"][0]

    # Viewer does NOT see criticality tiers
    res_viewer = gt.lifecycle_risk(role="viewer")
    assert res_viewer["risk_ranking"][0].get("critical_dependent_count") == "[MASKED_FOR_VIEWER]"
    assert "app_criticality" not in res_viewer["risk_ranking"][0]



def test_lifecycle_risk_status_filter():
    ranking = GraphTool().lifecycle_risk(role="viewer", status="Retire")["risk_ranking"]
    assert ranking and {r["lifecycle_status"] for r in ranking} == {"Retire"}
    assert len(ranking) < len(GraphTool().lifecycle_risk(role="viewer")["risk_ranking"])
