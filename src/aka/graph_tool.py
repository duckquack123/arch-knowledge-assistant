"""Graph tool for dependency mapping, impact analysis, and lifecycle risk.

Dependency Direction:
- In SQLite `dependencies(source_app_id, target_app_id)`:
  `source_app_id` DEPENDS ON `target_app_id`.
- Edge in NetworkX DiGraph: `source -> target` means source depends on target.
- If `target` (X) fails, `source` is affected.
- Downstream impact of X = all applications that transitively depend on X
  (i.e. nodes with a directed path to X, or successors in G.reverse()).
- Upstream dependencies of X = systems that X directly or transitively depends upon
  (successors of X in G).
"""

from difflib import SequenceMatcher
import re
import sqlite3
from typing import Any, Dict, List, Optional, Set, Tuple
import networkx as nx

from aka.config import settings
from aka.db import get_connection
from aka.tracing import traceable


class GraphTool:
    # Fields reported for each application and dependency
    node_fields: Tuple[str, ...] = ("name", "criticality", "lifecycle_status", "hosting", "business_unit")
    edge_fields: Tuple[str, ...] = ("dependency_type", "data_classification")

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path
        self.graph: nx.DiGraph = nx.DiGraph()
        self.app_metadata: Dict[str, Dict[str, Any]] = {}
        self.name_to_id: Dict[str, str] = {}
        self._load_graph()

    def _load_graph(self) -> None:
        """Load applications and dependencies from SQLite into NetworkX."""
        conn = get_connection(read_only=True, db_path=self.db_path)
        cursor = conn.cursor()

        # Load applications
        cursor.execute(
            """
            SELECT id, name, business_unit, hosting, criticality, lifecycle_status,
                   go_live_date, end_of_life_date
            FROM applications
            """
        )
        for row in cursor.fetchall():
            app_id = row["id"]
            meta = dict(row)
            self.app_metadata[app_id] = meta
            self.name_to_id[row["name"].strip().lower()] = app_id
            self.graph.add_node(app_id, **meta)

        # Load dependencies: source DEPENDS ON target
        cursor.execute(
            """
            SELECT source_app_id, target_app_id, dependency_type, data_classification
            FROM dependencies
            """
        )
        for row in cursor.fetchall():
            src = row["source_app_id"]
            tgt = row["target_app_id"]
            if src in self.graph and tgt in self.graph:
                self.graph.add_edge(
                    src,
                    tgt,
                    dependency_type=row["dependency_type"],
                    data_classification=row["data_classification"],
                )
        conn.close()

    def resolve_app(self, query: str) -> Dict[str, Any]:
        """Resolve application name or ID using fuzzy matching.
        Returns:
            {
                "status": "resolved" | "ambiguous" | "not_found",
                "app_id": Optional[str],
                "app_name": Optional[str],
                "candidates": List[Dict[str, Any]]
            }
        """
        q = query.strip()
        q_upper = q.upper()

        # Direct ID match
        if q_upper in self.app_metadata:
            return {
                "status": "resolved",
                "app_id": q_upper,
                "app_name": self.app_metadata[q_upper]["name"],
                "candidates": [{"id": q_upper, "name": self.app_metadata[q_upper]["name"], "score": 1.0}],
            }

        # Exact name match (case-insensitive)
        q_lower = q.lower()
        if q_lower in self.name_to_id:
            matched_id = self.name_to_id[q_lower]
            return {
                "status": "resolved",
                "app_id": matched_id,
                "app_name": self.app_metadata[matched_id]["name"],
                "candidates": [{"id": matched_id, "name": self.app_metadata[matched_id]["name"], "score": 1.0}],
            }

        # Check if any application name or ID is contained as a substring inside the query
        contained_matches = []
        for app_id, meta in self.app_metadata.items():
            name = meta["name"]
            # Whole words only, so that a short name like "web" does not match "website"
            found = [
                label for label in (name, meta.get("slug"), app_id)
                if label and re.search(rf"(?<!\w){re.escape(label.lower())}(?!\w)", q_lower)
            ]
            if found:
                contained_matches.append((max(map(len, found)), app_id, name))
        if contained_matches:
            # Sort by longest matching name to avoid partial collisions
            contained_matches.sort(key=lambda x: x[0], reverse=True)
            best_contained = contained_matches[0]
            # Check if there are other candidates of equal length (e.g. spelling variants)
            same_length = [m for m in contained_matches if m[0] == best_contained[0]]
            if len(same_length) == 1:
                return {
                    "status": "resolved",
                    "app_id": best_contained[1],
                    "app_name": best_contained[2],
                    "candidates": [{"id": best_contained[1], "name": best_contained[2], "score": 1.0}],
                }
            else:
                return {
                    "status": "ambiguous",
                    "app_id": None,
                    "app_name": None,
                    "candidates": [{"id": m[1], "name": m[2], "score": 1.0} for m in same_length],
                    "message": f"Ambiguous application reference in query: " + ", ".join([f"{m[2]} ({m[1]})" for m in same_length]),
                }

        # Fuzzy match across all names and IDs
        scores: List[Tuple[float, str, str]] = []
        for app_id, meta in self.app_metadata.items():
            name = meta["name"]
            # Check ratio with name and substrings
            ratio1 = max(
                SequenceMatcher(None, q_lower, label.lower()).ratio() for label in (name, meta.get("slug")) if label
            )
            # Bonus for substring containment
            if q_lower in name.lower():
                ratio1 = max(ratio1, 0.88)
            scores.append((ratio1, app_id, name))

        scores.sort(key=lambda x: x[0], reverse=True)
        top_candidates = [
            {"id": s[1], "name": s[2], "score": round(s[0], 3)}
            for s in scores if s[0] >= 0.50
        ][:10]

        if not top_candidates or top_candidates[0]["score"] < 0.60:
            return {
                "status": "not_found",
                "app_id": None,
                "app_name": None,
                "candidates": [],
                "message": f"Application '{query}' could not be identified in the architecture repository.",
            }

        # Check for ambiguity: if top two are within 0.08 of each other and both > 0.70
        if (
            len(top_candidates) > 1
            and top_candidates[0]["score"] >= 0.70
            and (top_candidates[0]["score"] - top_candidates[1]["score"]) < 0.08
        ):
            # Offer every application that matches about as well as the best one
            close = [c for c in top_candidates if top_candidates[0]["score"] - c["score"] < 0.08]
            return {
                "status": "ambiguous",
                "app_id": None,
                "app_name": None,
                "candidates": close,
                "message": (
                    f"Ambiguous application name '{query}'. Multiple candidates matched: "
                    + ", ".join([f"{c['name']} ({c['id']})" for c in close])
                ),
            }

        # Single clear match
        best = top_candidates[0]
        return {
            "status": "resolved",
            "app_id": best["id"],
            "app_name": best["name"],
            "candidates": [best],
        }

    @traceable("downstream_impact", run_type="tool")
    def downstream_impact(self, app: str, depth: Optional[int] = None) -> Dict[str, Any]:
        """Find all applications that transitively depend on `app` (dependents).
        If `app` fails, these systems are impacted.
        In graph where src -> tgt means src depends on tgt, dependents of tgt
        are ancestors in G, which corresponds to successors in G.reverse().
        """
        res = self.resolve_app(app)
        if res["status"] != "resolved":
            return {"error": res.get("message", "Application resolution failed"), "resolution": res}

        target_id = res["app_id"]
        rev_g = self.graph.reverse()

        # BFS in reversed graph
        impacted_nodes: Set[str] = set()
        edge_details: List[Dict[str, Any]] = []

        if depth is not None and depth > 0:
            lengths = nx.single_source_shortest_path_length(rev_g, target_id, cutoff=depth)
            impacted_nodes = set(lengths.keys()) - {target_id}
        else:
            impacted_nodes = set(nx.descendants(rev_g, target_id))

        # Collect edge details for direct / downstream links
        for node in impacted_nodes:
            for pred in rev_g.predecessors(node):
                if pred in impacted_nodes or pred == target_id:
                    # pred is depended on by node (i.e. node -> pred in original G)
                    edge_data = self.graph.get_edge_data(node, pred, default={})
                    edge_details.append({
                        "dependent_app_id": node,
                        "dependent_app_name": self.app_metadata[node]["name"],
                        "relies_on_app_id": pred,
                        **{field: edge_data.get(field, "unknown") for field in self.edge_fields},
                    })

        results = []
        for nid in sorted(impacted_nodes):
            meta = self.app_metadata[nid]
            results.append({"id": nid, **{field: meta[field] for field in self.node_fields}})

        return {
            "root_app_id": target_id,
            "root_app_name": res["app_name"],
            "total_impacted_dependents": len(results),
            "evidence_ids": [target_id] + [r["id"] for r in results],
            "impacted_applications": results,
            "dependency_edges": edge_details,
        }

    @traceable("upstream_dependencies", run_type="tool")
    def upstream_dependencies(self, app: str, depth: Optional[int] = None) -> Dict[str, Any]:
        """Find systems that `app` depends upon (successors in forward graph)."""
        res = self.resolve_app(app)
        if res["status"] != "resolved":
            return {"error": res.get("message", "Application resolution failed"), "resolution": res}

        source_id = res["app_id"]
        dep_nodes: Set[str] = set()

        if depth is not None and depth > 0:
            lengths = nx.single_source_shortest_path_length(self.graph, source_id, cutoff=depth)
            dep_nodes = set(lengths.keys()) - {source_id}
        else:
            dep_nodes = set(nx.descendants(self.graph, source_id))

        results = []
        for nid in sorted(dep_nodes):
            meta = self.app_metadata[nid]
            results.append({"id": nid, **{field: meta[field] for field in self.node_fields}})

        return {
            "app_id": source_id,
            "app_name": res["app_name"],
            "total_upstream_dependencies": len(results),
            "evidence_ids": [source_id] + [r["id"] for r in results],
            "upstream_applications": results,
        }

    @traceable("apps_by_technology", run_type="tool")
    def apps_by_technology(self, tech_name: str) -> Dict[str, Any]:
        """Find all applications using a specific technology."""
        conn = get_connection(read_only=True, db_path=self.db_path)
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT a.id, a.name, a.criticality, a.lifecycle_status, a.business_unit,
                   t.id AS tech_id, t.name AS tech_name, t.status AS tech_status,
                   t.support_end_date
            FROM applications a
            JOIN app_technologies at ON a.id = at.app_id
            JOIN technologies t ON at.tech_id = t.id
            WHERE LOWER(t.name) LIKE ? OR LOWER(t.id) = ?
            ORDER BY a.criticality, a.name
            """,
            (f"%{tech_name.strip().lower()}%", tech_name.strip().lower()),
        )
        rows = [dict(r) for r in cursor.fetchall()]
        conn.close()

        evidence_ids = list(set([r["id"] for r in rows] + [r["tech_id"] for r in rows]))
        return {
            "technology_query": tech_name,
            "count": len(rows),
            "evidence_ids": evidence_ids,
            "applications": rows,
        }

    @traceable("lifecycle_risk", run_type="tool")
    def lifecycle_risk(self, role: str = "architect", status: Optional[str] = None) -> Dict[str, Any]:
        """Rank applications at or near End-of-Life that have critical (Tier 1 or Tier 2) dependents.
        Dependents = applications that depend on this app (in-degree in forward graph).
        For viewer role: Criticality tiers MUST NOT be exposed (dependent counts only).
        """
        rev_g = self.graph.reverse()
        as_of = settings.as_of_date
        conn = get_connection(read_only=True, db_path=self.db_path)
        cursor = conn.cursor()

        # Find apps at or near end-of-life:
        # lifecycle_status in ('Retire', 'End-of-Life') OR end_of_life_date <= '2027-11-15'
        cursor.execute(
            """
            SELECT id, name, business_unit, criticality, lifecycle_status, end_of_life_date
            FROM applications
            WHERE lifecycle_status IN ('Retire', 'End-of-Life')
               OR (end_of_life_date IS NOT NULL AND end_of_life_date <= '2027-11-15')
            """
        )
        candidate_apps = [
            dict(r) for r in cursor.fetchall() if status is None or r["lifecycle_status"] == status
        ]
        conn.close()

        ranked_risks = []
        for app in candidate_apps:
            app_id = app["id"]
            # All applications that depend on this app (ancestors in forward G)
            dependents = set(nx.descendants(rev_g, app_id))
            critical_dependents = []
            all_dependents_list = []

            for dep_id in dependents:
                dep_meta = self.app_metadata[dep_id]
                crit = dep_meta.get("criticality", "")
                if crit in ["Tier 1", "Tier 2"]:
                    critical_dependents.append(dep_id)
                all_dependents_list.append(dep_id)

            # Asking for one status means all of its applications, including those nothing depends on
            if dependents or status:
                record: Dict[str, Any] = {
                    "app_id": app_id,
                    "app_name": app["name"],
                    "business_unit": app["business_unit"],
                    "lifecycle_status": app["lifecycle_status"],
                    "end_of_life_date": app["end_of_life_date"],
                    "total_dependent_count": len(dependents),
                    "critical_dependent_count": len(critical_dependents),
                }
                if role == "viewer":
                    # Role guardrail: viewer must NOT see criticality tiers or which dependents are Tier 1/2
                    record["critical_dependent_count"] = "[MASKED_FOR_VIEWER]"
                    record["dependent_sample_ids"] = list(dependents)[:5]
                else:
                    record["app_criticality"] = app["criticality"]
                    record["critical_dependent_ids"] = list(critical_dependents)

                ranked_risks.append(record)

        # Rank by total dependents and critical dependents
        ranked_risks.sort(
            key=lambda x: (
                x.get("critical_dependent_count") if isinstance(x.get("critical_dependent_count"), int) else 0,
                x["total_dependent_count"],
            ),
            reverse=True,
        )

        all_evidence_ids = [r["app_id"] for r in ranked_risks]
        return {
            "as_of_date": as_of,
            "role": role,
            "lifecycle_status_filter": status or "none (at or near end-of-life)",
            "total_at_risk_applications": len(ranked_risks),
            "evidence_ids": all_evidence_ids[:20],
            "risk_ranking": ranked_risks,
        }

    @traceable("shortest_dependency_path", run_type="tool")
    def shortest_dependency_path(self, a: str, b: str) -> Dict[str, Any]:
        """Find shortest dependency path between application A and B."""
        res_a = self.resolve_app(a)
        res_b = self.resolve_app(b)

        if res_a["status"] != "resolved":
            return {"error": f"Could not resolve application A: {a}", "resolution": res_a}
        if res_b["status"] != "resolved":
            return {"error": f"Could not resolve application B: {b}", "resolution": res_b}

        id_a = res_a["app_id"]
        id_b = res_b["app_id"]

        # Check path A -> B (A depends on B)
        path = None
        direction = ""
        try:
            path = nx.shortest_path(self.graph, source=id_a, target=id_b)
            direction = f"{res_a['app_name']} depends on {res_b['app_name']}"
        except nx.NetworkXNoPath:
            # Check B -> A
            try:
                path = nx.shortest_path(self.graph, source=id_b, target=id_a)
                direction = f"{res_b['app_name']} depends on {res_a['app_name']}"
            except nx.NetworkXNoPath:
                path = None

        if path:
            steps = []
            for i in range(len(path) - 1):
                u, v = path[i], path[i + 1]
                edge_data = self.graph.get_edge_data(u, v, default={})
                steps.append({
                    "from_app_id": u,
                    "from_app_name": self.app_metadata[u]["name"],
                    "to_app_id": v,
                    "to_app_name": self.app_metadata[v]["name"],
                    **{field: edge_data.get(field, "unknown") for field in self.edge_fields},
                })
            return {
                "source": res_a["app_name"],
                "target": res_b["app_name"],
                "direction": direction,
                "path_length": len(path) - 1,
                "evidence_ids": path,
                "path": [f"{self.app_metadata[nid]['name']} ({nid})" for nid in path],
                "steps": steps,
            }
        else:
            return {
                "source": res_a["app_name"],
                "target": res_b["app_name"],
                "evidence_ids": [id_a, id_b],
                "path": [],
                "message": f"No dependency path exists between {res_a['app_name']} and {res_b['app_name']}.",
            }
