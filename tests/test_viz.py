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


def test_diagram_source_escapes_names_and_keeps_edge_direction():
    from aka.viz import impact_dot, path_dot

    apps = [{"id": "B", "name": 'Led"ger\\', "lifecycle_status": "Retire"}]
    dot, shown = impact_dot("A", "Root", apps, [{"dependent_app_id": "B", "relies_on_app_id": "A"}])
    assert shown == 1 and '"B" -> "A";' in dot and "B · Retire" in dot
    assert 'Led\\"ger\\\\' in dot
    step = {"from_app_id": "A", "from_app_name": "x", "to_app_id": "B", "to_app_name": "y"}
    assert '"A" -> "B";' in path_dot([step])
