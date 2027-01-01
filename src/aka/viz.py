"""Select the part of a blast radius that is small enough to draw."""
from collections import defaultdict, deque
from typing import Any, Dict, List, Tuple


def impact_subgraph(
    root_id: str, dependency_edges: List[Dict[str, Any]], limit: int = 25
) -> Tuple[List[str], List[Tuple[str, str]]]:
    """Return (dependents nearest to the root, real edges among them and the root).

    Walking outwards from the root guarantees that every displayed application has a real
    dependency path to it, so no connecting edges need to be invented.
    """
    dependents = defaultdict(set)
    for edge in dependency_edges:
        dependents[edge["relies_on_app_id"]].add(edge["dependent_app_id"])

    shown = [root_id]
    seen = {root_id}
    queue = deque([root_id])
    while queue and len(shown) <= limit:
        for app_id in sorted(dependents[queue.popleft()] - seen):
            if len(shown) > limit:
                break
            seen.add(app_id)
            shown.append(app_id)
            queue.append(app_id)

    edges = [
        (edge["dependent_app_id"], edge["relies_on_app_id"])
        for edge in dependency_edges
        if edge["dependent_app_id"] in seen and edge["relies_on_app_id"] in seen
    ]
    return shown[1:], edges


# (fill, border) per status. The status is also written in each box, so colour is never the only cue.
NODE_COLORS = {
    "Hold": ("#fff3cf", "#b98900"),
    "Retire": ("#ffe3d1", "#c75a1b"),
    "End-of-Life": ("#fbdada", "#bd3535"),
}
DEFAULT_NODE_COLOR = ("#eaf1fa", "#6f8db0")
ROOT_NODE_COLOR = ("#1f5fbf", "#1f5fbf")
# GitLab services have no lifecycle status, so their layer is shown instead
LAYER_NAMES = {"sv": "service", "lb": "load balancer", "stor": "storage", "db": "database", "inf": "infrastructure"}


def _quote(text: str) -> str:
    return '"' + str(text).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ") + '"'


def _node(app_id: str, name: str, status: str = "", is_root: bool = False) -> str:
    fill, border = ROOT_NODE_COLOR if is_root else NODE_COLORS.get(status, DEFAULT_NODE_COLOR)
    name = name if len(name) <= 34 else name[:33] + "…"
    detail = f"{app_id} · {status}" if status else app_id
    label = _quote(name)[:-1] + "\\n" + _quote(detail)[1:]
    font = "#ffffff" if is_root else "#14263b"
    return f'{_quote(app_id)} [label={label}, fillcolor="{fill}", color="{border}", fontcolor="{font}"];'


def _digraph(rankdir: str, lines: List[str]) -> str:
    return "\n".join([
        "digraph {",
        f'rankdir={rankdir}; bgcolor="transparent"; nodesep=0.14; ranksep=0.7;',
        'node [shape=box, style="filled,rounded", fontname="Helvetica", fontsize=11, margin="0.14,0.07"];',
        'edge [color="#7f93aa", arrowsize=0.6];',
        *lines,
        "}",
    ])


def impact_dot(
    root_id: str, root_name: str, impacted_apps: List[Dict[str, Any]], dependency_edges: List[Dict[str, Any]],
    limit: int = 25,
) -> Tuple[str, int]:
    """Graphviz source for a blast radius, and how many dependents it shows. Arrows point at what is relied on."""
    shown, edges = impact_subgraph(root_id, dependency_edges, limit)
    apps = {app["id"]: app for app in impacted_apps}
    lines = [_node(root_id, root_name, is_root=True)]
    for app_id in shown:
        app = apps[app_id]
        status = app.get("lifecycle_status") or LAYER_NAMES.get(app.get("tier"), app.get("tier")) or ""
        lines.append(_node(app_id, app["name"], status))
    lines += [f"{_quote(source)} -> {_quote(target)};" for source, target in sorted(set(edges))]
    return _digraph("RL", lines), len(shown)


def path_dot(steps: List[Dict[str, Any]]) -> str:
    """Graphviz source for a dependency path, in the order it is followed."""
    names = {steps[0]["from_app_id"]: steps[0]["from_app_name"]}
    names.update({step["to_app_id"]: step["to_app_name"] for step in steps})
    lines = [_node(app_id, name, is_root=number == 0) for number, (app_id, name) in enumerate(names.items())]
    lines += [f"{_quote(step['from_app_id'])} -> {_quote(step['to_app_id'])};" for step in steps]
    return _digraph("LR", lines)
