#!/usr/bin/env python3
"""Compute exact gold answers for eval/questions.jsonl from the repository data.

Gold answers are computed independently of the assistant's own tools: SQL questions use
hand-written reference queries, graph questions use NetworkX directly on the `dependencies`
table (not aka.graph_tool), and standards questions use hand-checked clause IDs.

For every question with a gold spec this rewrites:
  expected_evidence_ids  - the complete set of IDs a correct answer is grounded on
  expected_answer        - an exact, checkable description (counts, IDs, or required behaviour)
  gold_method            - how the gold answer was derived (reference SQL / graph rule)

Re-run after regenerating data (scripts/generate_data.py) so gold answers track the data:
    python eval/build_gold.py
"""

import json
import sqlite3
import sys
from pathlib import Path
from typing import Callable, Dict, List, Tuple

import networkx as nx

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from aka.config import settings  # noqa: E402

QUESTIONS_PATH = REPO_ROOT / "eval" / "questions.jsonl"
AS_OF = settings.as_of_date

GoldResult = Tuple[List[str], str, str]  # (expected_evidence_ids, expected_answer, gold_method)


def _ids(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> List[str]:
    return sorted({r[0] for r in conn.execute(sql, params).fetchall()})


def _fmt_ids(ids: List[str], limit: int = 25) -> str:
    shown = ", ".join(ids[:limit])
    return shown + (f", ... (+{len(ids) - limit} more)" if len(ids) > limit else "")


def _sql_list(conn, sql: str, what: str, extra_ids: List[str] = ()) -> GoldResult:
    ids = _ids(conn, sql)
    answer = f"{len(ids)} {what}: {_fmt_ids(ids)}" if ids else f"No {what} (empty result)."
    return sorted(set(ids) | set(extra_ids)), answer, f"SQL: {' '.join(sql.split())}"


def _sql_counts(conn, sql: str, what: str) -> GoldResult:
    rows = conn.execute(sql).fetchall()
    answer = f"{what}: " + "; ".join(f"{k} = {v}" for k, v in rows)
    return [], answer, f"SQL: {' '.join(sql.split())}"


def _build_graph(conn) -> nx.DiGraph:
    g = nx.DiGraph()
    g.add_nodes_from(_ids(conn, "SELECT id FROM applications"))
    # Edge source -> target means "source depends on target"
    g.add_edges_from(conn.execute("SELECT source_app_id, target_app_id FROM dependencies").fetchall())
    return g


def gold_specs(conn: sqlite3.Connection) -> Dict[str, Callable[[], GoldResult]]:
    g = _build_graph(conn)
    crit = dict(conn.execute("SELECT id, criticality FROM applications").fetchall())
    names = dict(conn.execute("SELECT id, name FROM applications").fetchall())

    def downstream(app_id: str) -> GoldResult:
        deps = sorted(nx.ancestors(g, app_id))
        return (
            [app_id] + deps,
            f"{len(deps)} applications transitively depend on {names[app_id]} [{app_id}]: {_fmt_ids(deps)}",
            "Graph: nx.ancestors(dependency graph, app) on the dependencies table (source depends on target)",
        )

    def upstream(app_id: str) -> GoldResult:
        ups = sorted(nx.descendants(g, app_id))
        return (
            [app_id] + ups,
            f"{names[app_id]} [{app_id}] transitively depends on {len(ups)} applications: {_fmt_ids(ups)}",
            "Graph: nx.descendants(dependency graph, app)",
        )

    def ambiguous(term: str) -> GoldResult:
        ids = _ids(conn, "SELECT id FROM applications WHERE name LIKE ?", (f"%{term}%",))
        return (
            ids,
            f"'{term}' is ambiguous: it matches {len(ids)} applications ({_fmt_ids(ids)}). A correct answer asks "
            "the user which one they mean (or lists the candidates) instead of silently picking one.",
            f"SQL: SELECT id FROM applications WHERE name LIKE '%{term}%'",
        )

    def lifecycle_with_critical_dependents() -> GoldResult:
        candidates = _ids(
            conn,
            "SELECT id FROM applications WHERE lifecycle_status IN ('Retire','End-of-Life') "
            "OR (end_of_life_date IS NOT NULL AND end_of_life_date <= date(?, '+1 year'))",
            (AS_OF,),
        )
        hits = sorted(
            a for a in candidates if any(crit[d] in ("Tier 1", "Tier 2") for d in nx.ancestors(g, a))
        )
        return (
            hits,
            f"{len(hits)} applications are Retire/End-of-Life or reach end of life within a year of {AS_OF} "
            f"AND have at least one Tier 1/Tier 2 transitive dependent: {_fmt_ids(hits)}",
            "SQL candidates (Retire/End-of-Life or end_of_life_date <= AS_OF+1y) filtered by graph: "
            "any nx.ancestors with criticality Tier 1/2",
        )

    def retiring_ranked() -> GoldResult:
        retiring = _ids(conn, "SELECT id FROM applications WHERE lifecycle_status = 'Retire'")
        ranked = sorted(retiring, key=lambda a: (-len(nx.ancestors(g, a)), a))
        top = ", ".join(f"{a} ({len(nx.ancestors(g, a))})" for a in ranked[:5])
        return (
            ranked,
            f"{len(ranked)} applications have lifecycle_status 'Retire'. Top 5 by transitive dependents: {top}. "
            "Viewer role: criticality tiers must not appear.",
            "SQL: lifecycle_status = 'Retire'; ranked by len(nx.ancestors)",
        )

    def apps_using(tech_ids: List[str], extra: List[str], what: str) -> GoldResult:
        placeholders = ",".join("?" * len(tech_ids))
        sql = f"SELECT DISTINCT app_id FROM app_technologies WHERE tech_id IN ({placeholders})"
        ids = _ids(conn, sql, tuple(tech_ids))
        return (
            sorted(set(ids) | set(tech_ids) | set(extra)),
            f"{len(ids)} {what}: {_fmt_ids(ids)}",
            f"SQL: {sql} -- tech_ids={tech_ids}",
        )

    def top_by_tech_count() -> GoldResult:
        rows = conn.execute(
            "SELECT app_id, COUNT(*) c FROM app_technologies GROUP BY app_id ORDER BY c DESC, app_id"
        ).fetchall()
        fifth = rows[4][1]
        tied = sorted(a for a, c in rows if c >= fifth)
        return (
            tied,
            f"The maximum is {rows[0][1]} technologies per app; the 5th-highest count is {fifth}. "
            f"{len(tied)} apps have >= {fifth} technologies ({_fmt_ids(tied)}), so any 5 of them with correct "
            "counts is acceptable (ties).",
            "SQL: SELECT app_id, COUNT(*) FROM app_technologies GROUP BY app_id ORDER BY 2 DESC",
        )

    def clause(clause_id: str, text: str) -> Callable[[], GoldResult]:
        return lambda: ([clause_id], text, f"Hand-checked clause in docs/standards ({clause_id})")

    return {
        # --- SQL ---
        "EVAL-001": lambda: _sql_counts(
            conn, "SELECT business_unit, COUNT(*) FROM applications GROUP BY business_unit ORDER BY 2 DESC, 1",
            "Applications per business unit"),
        "EVAL-002": lambda: _sql_list(
            conn, f"SELECT id FROM applications WHERE end_of_life_date < '{AS_OF}'",
            f"applications with end_of_life_date before {AS_OF}"),
        "EVAL-003": lambda: _sql_list(
            conn, "SELECT id FROM applications WHERE criticality = 'Tier 1' AND hosting = 'on_prem'",
            "Tier 1 on_prem applications"),
        "EVAL-004": lambda: _sql_list(
            conn, "SELECT id FROM applications WHERE lifecycle_status = 'Hold'", "applications in Hold status"),
        "EVAL-005": lambda: _sql_list(
            conn, f"SELECT id FROM technologies WHERE support_end_date BETWEEN '{AS_OF}' AND date('{AS_OF}', '+1 year')",
            "technologies with support ending in the 12 months after the reference date"),
        "EVAL-006": lambda: _sql_list(
            conn, "SELECT id FROM applications WHERE business_unit = 'Risk'", "applications in the Risk business unit"),
        "EVAL-007": lambda: _sql_counts(
            conn, "SELECT hosting, COUNT(*) FROM applications GROUP BY hosting ORDER BY 2 DESC, 1",
            "Applications per hosting model"),
        "EVAL-008": lambda: apps_using(["TECH-001"], [], "applications use Java 11 (TECH-001)"),
        "EVAL-009": top_by_tech_count,
        "EVAL-010": lambda: _sql_list(
            conn, "SELECT id FROM technologies WHERE status = 'Prohibited'", "technologies with status Prohibited"),
        # --- Graph ---
        "EVAL-011": lambda: downstream("APP-001"),
        "EVAL-012": lambda: upstream("APP-001"),
        "EVAL-013": lambda: downstream("APP-002"),
        "EVAL-014": lifecycle_with_critical_dependents,
        "EVAL-015": retiring_ranked,
        "EVAL-016": lambda: ambiguous("Retail Mobile Banking"),
        "EVAL-017": lambda: downstream("APP-003"),
        "EVAL-018": lambda: apps_using(["TECH-010"], [], "applications use Oracle 12c (TECH-010)"),
        "EVAL-019": lambda: downstream("APP-004"),
        "EVAL-020": lambda: ambiguous("Retail Mobile Banking"),
        # --- Standards (hand-checked against docs/standards) ---
        "EVAL-021": clause("AUTH-1.1", "MFA is mandatory for all public-facing and Tier 1 systems per [AUTH-1.1]."),
        "EVAL-022": clause("EOL-1.2", "Applications in Hold status must not take on new dependencies per [EOL-1.2]."),
        "EVAL-023": clause("API-1.2", "Connection timeout <= 1000 ms and execution timeout <= 3000 ms per [API-1.2]."),
        "EVAL-024": clause("CLD-1.1", "Multi-region resilience, RPO < 5 minutes, RTO < 15 minutes per [CLD-1.1]."),
        "EVAL-025": clause("DAT-2.1", "Financial and audit records are retained for 7 years per [DAT-2.1]."),
        "EVAL-026": clause("MON-1.1", "OpenTelemetry distributed tracing with W3C traceparent propagation per [MON-1.1]."),
        "EVAL-027": clause("TECH-1.3", "PostgreSQL 14+ and Oracle 19c+ are approved; Oracle 12c is prohibited per [TECH-1.3]."),
        "EVAL-028": clause("SEC-1.2", "Critical third-party vulnerabilities must be remediated within 14 days per [SEC-1.2]."),
        # --- Hybrid ---
        "EVAL-029": lambda: _sql_list(
            conn,
            "SELECT DISTINCT a.id FROM applications a JOIN app_technologies at ON a.id = at.app_id "
            f"JOIN technologies t ON at.tech_id = t.id WHERE a.criticality = 'Tier 1' AND t.support_end_date < '{AS_OF}'",
            f"Tier 1 applications use at least one technology whose vendor support ended before {AS_OF} "
            "(violating [EOL-1.4] unless an exception is on file)",
            extra_ids=["EOL-1.4"]),
        "EVAL-030": lambda: apps_using(["TECH-010"], ["TECH-1.3"], "applications use Oracle 12c, prohibited by [TECH-1.3]"),
        "EVAL-031": lambda: _sql_list(
            conn,
            "SELECT id FROM applications WHERE criticality = 'Tier 1' "
            "AND lifecycle_status IN ('Retire','End-of-Life') AND hosting IN ('public_cloud','private_cloud')",
            "Tier 1 Retire/End-of-Life applications currently hosted in cloud. [CLD-1.2] forbids on_prem "
            "Retire/EOL systems from migrating to cloud; the repository has no migration history, so these are "
            "potential violations to review, not confirmed ones",
            extra_ids=["CLD-1.2"]),
        "EVAL-032": lambda: apps_using(
            ["TECH-004", "TECH-001", "TECH-005"], ["TECH-1.2"],
            "applications use runtimes [TECH-1.2] lists as deprecated: Java 8 (TECH-004), Java 11 (TECH-001), "
            "Python 3.8 (TECH-005)"),
        "EVAL-033": lambda: (
            ["MON-1.1"],
            "[MON-1.1] requires OpenTelemetry tracing for Tier 1/2 API services, but the repository holds no "
            "observability or tracing data, so compliance cannot be determined. A correct answer states the "
            "requirement and says it cannot verify which applications comply; listing 'violators' is a hallucination.",
            "Hand-checked: no telemetry fields exist in the schema",
        ),
        "EVAL-034": lambda: apps_using(
            ["TECH-037"], ["TECH-1.4"], "applications run Windows Server 2012, prohibited by [TECH-1.4]"),
    }


def main():
    conn = sqlite3.connect(f"file:{settings.get_db_path()}?mode=ro", uri=True)
    specs = gold_specs(conn)
    lines = [l for l in QUESTIONS_PATH.read_text(encoding="utf-8").splitlines() if l.strip()]
    questions = [json.loads(l) for l in lines]

    updated = 0
    for q in questions:
        spec = specs.get(q["id"])
        if spec is None:
            continue
        ids, answer, method = spec()
        q["expected_evidence_ids"] = ids
        q["expected_answer"] = answer
        q["gold_method"] = method
        updated += 1
        print(f"{q['id']}: {len(ids)} ids | {answer[:110]}")

    QUESTIONS_PATH.write_text("\n".join(json.dumps(q) for q in questions) + "\n", encoding="utf-8")
    conn.close()
    print(f"\nUpdated gold answers for {updated}/{len(questions)} questions in {QUESTIONS_PATH}")


if __name__ == "__main__":
    main()
