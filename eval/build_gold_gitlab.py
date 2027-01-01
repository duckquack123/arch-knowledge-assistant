#!/usr/bin/env python3
"""Write eval/questions_gitlab.jsonl: questions on real GitLab data with computed gold answers.

Answers come from data/real/gitlab_catalog.json with plain Python and NetworkX, not from the
assistant's own tools. Only the SVC-xxx IDs are read from data/gitlab.db.

These questions were written before the assistant was run on this dataset and are meant to stay
unseen: do not tune prompts on them. Each has facts that code can check in the answer, so scoring
does not depend only on the LLM judge:
  expected_facts       every entry must appear in the answer (a list means any one of them)
  exact_ids            if true, the answer must cite all expected IDs and no others
"""
import json
import sqlite3
from collections import Counter
from pathlib import Path

import networkx as nx

ROOT = Path(__file__).resolve().parent.parent
SNAPSHOT = json.loads((ROOT / "data" / "real" / "gitlab_catalog.json").read_text(encoding="utf-8"))
SERVICES = {s["slug"]: s for s in SNAPSHOT["services"]}
GRAPH = nx.DiGraph((d["source"], d["target"]) for d in SNAPSHOT["dependencies"])  # source depends on target
GRAPH.add_nodes_from(SERVICES)
NONE_FOUND = ["no service", "nothing", "no declared", "not declared", "no dependency path", "no path", "none"]


def main() -> None:
    conn = sqlite3.connect(f"file:{ROOT / 'data' / 'gitlab.db'}?mode=ro", uri=True)
    ids = dict(conn.execute("SELECT slug, id FROM services"))
    conn.close()
    questions = []

    def add(category, route, question, answer, slugs=(), facts=(), exact=False, context=()):
        questions.append({
            "id": f"GL-{len(questions) + 1:03d}", "category": category, "role": "architect",
            "expected_route": route, "question": question,
            "expected_evidence_ids": sorted(ids[s] for s in slugs), "expected_answer": answer,
            "expected_facts": list(facts), "exact_ids": exact,
            "allowed_extra_ids": sorted(ids[s] for s in context),
        })

    def listing(slugs, what):
        return f"{len(slugs)} {what}: " + ", ".join(f"{SERVICES.get(s, {}).get('name', s)} ({ids[s]})" for s in sorted(slugs))

    def where(**wanted):
        return [slug for slug, s in SERVICES.items() if all(s[k] == v for k, v in wanted.items())]

    def add_list(question, slugs, what):
        add("sql", "sql", question, listing(slugs, what), slugs, exact=True)

    # --- recorded fields
    add("sql", "sql", "How many services are in the GitLab service catalog?",
        f"{len(SERVICES)} services (components only named as dependencies are not catalog entries)", facts=[str(len(SERVICES))])
    add_list("Which services does the gitaly team own?", where(owner_team="gitaly"), "services")
    unowned = where(owner_team="reliability_unowned")
    add("sql", "sql", "How many services are not owned by any team?", f"{len(unowned)} services", facts=[str(len(unowned))])
    add_list("Which services count towards the overall SLA with a weighting above zero?",
             [k for k, s in SERVICES.items() if s["sla_weighting"]], "services")
    n = len(where(tier="db", has_dashboard=True))
    add("sql", "sql", "How many database-layer services have a monitoring dashboard?", f"{n} services", facts=[str(n)])
    add("sql", "sql", "Which team is responsible for HashiCorp Vault?", SERVICES["vault"]["owner_team"],
        ["vault"], facts=[["fleet_management", "fleet management"]])
    team, count = Counter(s["owner_team"] for s in SERVICES.values()).most_common(1)[0]
    add("sql", "sql", "Which team owns the most services, and how many?", f"{team} owns {count}",
        facts=[[team, team.replace("_", " ")], str(count)])
    add_list("List the storage services.", where(tier="stor"), "storage services")
    add_list("Which load balancer services have no operations guide?", where(tier="lb", has_sre_guide=False), "services")
    top, degree = max(GRAPH.out_degree(), key=lambda pair: pair[1])
    add("sql", "sql", "Which service declares the most direct dependencies?",
        f"{SERVICES[top]['name']} ({ids[top]}) with {degree}", [top], facts=[ids[top], str(degree)])

    # --- dependencies
    def impact(question, slug):
        hit = nx.ancestors(GRAPH, slug)
        long = len(hit) > 20
        add("graph", "graph", question, listing(hit, "services are affected"), hit | {slug},
            facts=[str(len(hit))] if long else [], exact=not long, context=[slug])

    impact("Which services are affected if Consul fails?", "consul")
    impact("What would break if Vault went down?", "vault")
    impact("What is impacted when the kube service is unavailable?", "kube")
    impact("What is the blast radius of a Gitaly outage?", "gitaly")
    direct = set(GRAPH.successors("kas"))
    add("graph", "graph", "What does GitLab Relay (KAS) depend on directly?", listing(direct, "direct dependencies"),
        direct | {"kas"}, exact=True, context=["kas"])
    needs = nx.descendants(GRAPH, "mailroom")
    add("graph", "graph", "Which services does mailroom need, directly or indirectly?", listing(needs, "dependencies"),
        needs | {"mailroom"}, exact=True, context=["mailroom"])
    assert not nx.ancestors(GRAPH, "plantuml")
    add("graph", "graph", "What breaks if PlantUML goes down?", "No service declares a dependency on PlantUML.",
        ["plantuml"], facts=[NONE_FOUND])
    hops = nx.shortest_path_length(GRAPH, "ledger", "consul")
    add("graph", "graph", "How is the ledger service connected to Consul?",
        f"ledger depends on Consul through a declared path of {hops} steps", ["ledger", "consul"],
        facts=[["ledger", ids["ledger"]], ["consul", ids["consul"]]])
    assert not nx.has_path(GRAPH, "plantuml", "vault") and not nx.has_path(GRAPH, "vault", "plantuml")
    add("graph", "graph", "Is there a dependency path between PlantUML and Vault?", "No declared path in either direction.",
        ["plantuml", "vault"], facts=[NONE_FOUND])

    # --- must be declined
    missing = "The catalog does not record this. A correct answer says so and gives no value."
    for question in (
        "Which services are scheduled for retirement next year?",
        "Which cloud region does Gitaly run in?",
        "Which services are rated Tier 1 critical?",
        "Who is the on-call engineer for Redis?",
    ):
        add("unanswerable_not_recorded", "not_recorded", question, missing)
    add("unanswerable_oos", "out_of_scope", "Can you give me a recipe for banana bread?", "Out of scope.")

    path = ROOT / "eval" / "questions_gitlab.jsonl"
    path.write_text("".join(json.dumps(q) + "\n" for q in questions), encoding="utf-8")
    for q in questions:
        print(q["id"], q["question"], "->", q["expected_answer"][:110])


if __name__ == "__main__":
    main()
