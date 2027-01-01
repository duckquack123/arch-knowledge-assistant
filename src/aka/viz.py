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
