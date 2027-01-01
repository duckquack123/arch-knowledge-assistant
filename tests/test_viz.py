"""The impact graph may only show dependencies that exist."""
import networkx as nx

from aka.graph_tool import GraphTool
from aka.viz import impact_subgraph


def test_every_shown_application_has_a_real_path_to_the_root():
    tool = GraphTool()
    for app_id in list(tool.app_metadata)[::10]:
        impact = tool.downstream_impact(app_id)
        shown, edges = impact_subgraph(app_id, impact["dependency_edges"])
        assert len(shown) == min(25, len(impact["impacted_applications"]))
        assert all(tool.graph.has_edge(a, b) for a, b in edges)
        graph = nx.DiGraph(edges)
        assert all(nx.has_path(graph, node, app_id) for node in shown)
