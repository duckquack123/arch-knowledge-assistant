"""Streamlit web app for the Architecture Knowledge Assistant (AKA).

Three views: the assistant, an overview of the data, and the audit log (architect only).
Colours and fonts are in .streamlit/config.toml; diagrams come from aka.viz.
"""
import re
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import altair as alt
import httpx
import pandas as pd
import streamlit as st

# Add src to path
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from aka.answer_checks import ID
from aka.config import settings
from aka.datasets import DATASET_KEYS, get_pipeline
from aka.db import get_connection, get_schema_for_prompt
from aka.gitlab import PROFILE as GITLAB, SCHEMA_PROMPT as GITLAB_SCHEMA
from aka.governance import governance_layer
from aka.viz import LAYER_NAMES, impact_dot, path_dot

st.set_page_config(
    page_title="Architecture Knowledge Assistant",
    page_icon=":material/account_tree:",
    layout="wide",
)

st.html("""
<style>
.stMainBlockContainer { max-width: 72rem; padding-top: 4.75rem; }
.aka-hero {
  color: #fff; border-radius: 0.75rem; padding: 1.6rem 1.9rem;
  background-color: #123a6d;
  background-image:
    linear-gradient(rgba(255,255,255,.07) 1px, transparent 1px),
    linear-gradient(90deg, rgba(255,255,255,.07) 1px, transparent 1px);
  background-size: 22px 22px;
  display: flex; flex-wrap: wrap; gap: 1.2rem 3rem; align-items: center; justify-content: space-between;
}
.aka-hero h1 { color: #fff; font-size: 1.75rem; line-height: 1.2; margin: 0; padding: 0; text-wrap: balance; }
.aka-hero p { margin: .4rem 0 0; color: #cfdef0; max-width: 29rem; }
.aka-facts { display: flex; gap: 1.8rem; margin: 0; padding: 0; }
.aka-facts div { display: flex; flex-direction: column-reverse; margin: 0; }
.aka-facts dd { margin: 0; padding: 0; font-size: 1.5rem; font-weight: 650; line-height: 1.2; }
.aka-facts dt { color: #cfdef0; font-size: .85rem; font-weight: 400; }
[class*="st-key-example_"] button { justify-content: flex-start; text-align: left; min-height: 3.6rem; }
[class*="st-key-example_"] button > div { justify-content: flex-start; }
[class*="st-key-example_"] button p { white-space: normal; overflow: visible; text-align: left; }
</style>
""")

LIFECYCLE_ORDER = ["Adopt", "Hold", "Retire", "End-of-Life"]
ROUTES = {
    "sql": ("Database query", "database"),
    "graph": ("Dependency graph", "account_tree"),
    "rag": ("Standards search", "menu_book"),
    "hybrid": ("Database and standards", "join_inner"),
    "not_recorded": ("Not in this data", "do_not_disturb_on"),
    "out_of_scope": ("Out of scope", "block"),
}
ROLE_NOTES = {
    "architect": "Sees every field and the audit log.",
    "analyst": "Owner emails are hidden.",
    "viewer": "Owner names, emails and criticality are hidden.",
}
EXAMPLES = {
    "synthetic": [
        ("What applications are impacted if Core Payment Gateway fails?", "account_tree"),
        ("How many applications does each business unit manage?", "database"),
        ("What is the multi-factor authentication requirement for Tier 1 apps?", "menu_book"),
        ("Which Tier 1 applications use technologies that violate standard EOL-1.4?", "join_inner"),
        ("Which applications are scheduled for retirement but have active dependents?", "account_tree"),
        ("Show me the owner email for APP-001", "lock"),
    ],
    "gitlab": [
        ("Which services are affected if Redis fails?", "account_tree"),
        ("What does the Container Registry depend on?", "account_tree"),
        ("How many services does each team own?", "database"),
        ("Which services have no monitoring dashboard?", "database"),
        ("How is the ledger service connected to Consul?", "account_tree"),
        ("When will Gitaly be retired?", "do_not_disturb_on"),
    ],
}


# --- Data helpers ---
@st.cache_data(ttl=600, show_spinner=False)
def overview_counts(key: str) -> dict:
    """Counts for the header and the overview charts. Uses only fields that every role may see."""
    db_path = get_pipeline(key).sql_tool.db_path

    with closing(get_connection(read_only=True, db_path=db_path)) as conn:
        def groups(sql: str) -> list:
            return [(str(name), count) for name, count in map(tuple, conn.execute(sql))]

        def total(table: str) -> int:
            return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

        if key == "gitlab":
            layers = groups("SELECT tier, COUNT(*) FROM services WHERE tier IS NOT NULL GROUP BY tier ORDER BY 2 DESC")
            return {
                "facts": [("Services", total("services WHERE in_catalog = 1")), ("Dependencies", total("dependencies"))],
                "charts": [
                    ("Services by layer", [(LAYER_NAMES.get(n, n).capitalize(), c) for n, c in layers]),
                    ("Teams owning the most services", groups(
                        "SELECT owner_team, COUNT(*) FROM services WHERE owner_team IS NOT NULL "
                        "AND owner_team != 'reliability_unowned' GROUP BY owner_team ORDER BY 2 DESC, 1 LIMIT 8")),
                ],
            }
        lifecycle = dict(groups("SELECT lifecycle_status, COUNT(*) FROM applications GROUP BY 1"))
        return {
            "facts": [
                ("Applications", total("applications")), ("Dependencies", total("dependencies")),
                ("Technologies", total("technologies")),
            ],
            "charts": [
                ("Applications by lifecycle status", [(s, lifecycle.get(s, 0)) for s in LIFECYCLE_ORDER]),
                ("Applications by business unit", groups(
                    "SELECT business_unit, COUNT(*) FROM applications GROUP BY 1 ORDER BY 2 DESC, 1")),
            ],
        }


@st.cache_data(ttl=20, show_spinner=False)
def llm_is_ready() -> bool:
    """True if the configured server answers and serves the configured model."""
    try:
        reply = httpx.get(
            f"{settings.vllm_base_url}/models", timeout=1.5,
            headers={"Authorization": f"Bearer {settings.vllm_api_key}"},
        )
        return settings.llm_model in [model["id"] for model in reply.json()["data"]]
    except Exception:
        return False


def bar_chart(title: str, rows: list) -> None:
    dark = st.context.theme.type == "dark"
    ink, color = ("#e4ecf5", "#338ced") if dark else ("#14263b", "#257de0")
    base = alt.Chart(pd.DataFrame(rows, columns=["Group", "Count"])).encode(
        x=alt.X("Count:Q", axis=None),
        y=alt.Y("Group:N", sort=None, title=None,
                axis=alt.Axis(ticks=False, domain=False, labelPadding=8, labelLimit=240, labelFontSize=13, labelColor=ink)),
        tooltip=["Group", "Count"],
    )
    bars = base.mark_bar(size=18, color=color, cornerRadiusTopRight=4, cornerRadiusBottomRight=4)
    values = base.mark_text(align="left", dx=6, fontSize=13, color=ink).encode(text="Count:Q")
    st.markdown(f"**{title}**")
    st.altair_chart((bars + values).properties(height=32 * len(rows)).configure_view(stroke=None), width="stretch")


# --- Answers ---
def with_id_badges(text: str) -> str:
    """Show cited IDs such as [APP-001] as badges."""
    return re.sub(rf"(?<!`)\[({ID})\](?![(`])", r":blue-badge[\1]", text)


def render_response(res: dict) -> None:
    """The answer first; a diagram (where one helps) and the evidence are one click away."""
    evidence = res.get("evidence", {})
    evidence_ids = res.get("evidence_ids") or []
    impact = evidence.get("downstream_impact", {})
    steps = evidence.get("shortest_dependency_path", {}).get("steps")
    diagram = "Impact map" if impact.get("impacted_applications") else "Dependency path" if steps else None

    names = ["Answer", *([diagram] if diagram else []), "Evidence"]
    tabs = dict(zip(names, st.tabs(names)))

    with tabs["Answer"]:
        st.markdown(with_id_badges(res["answer"]))
        label, icon = ROUTES.get(res.get("route"), ("Unknown route", "help"))
        facts = [f":gray-badge[:material/{icon}: {label}]",
                 f":gray-badge[:material/timer: {res.get('latency_ms', 0) / 1000:.1f} s]"]
        if evidence_ids:
            records = "1 record" if len(evidence_ids) == 1 else f"{len(evidence_ids)} records"
            facts.append(f":gray-badge[:material/fact_check: {records} retrieved]")
        st.markdown(" ".join(facts))

    if diagram == "Impact map":
        with tabs[diagram]:
            dot, shown = impact_dot(
                impact.get("root_app_id", ""), impact.get("root_app_name", "Target"),
                impact["impacted_applications"], impact.get("dependency_edges", []), limit=12,
            )
            total = len(impact["impacted_applications"])
            closest = f"The {shown} closest of {total} affected. " if shown < total else ""
            st.caption(f"{closest}Each arrow points to what the box relies on.")
            st.graphviz_chart(dot, width="stretch")
    elif diagram:
        with tabs[diagram]:
            st.caption("Each arrow points to what the box relies on.")
            st.graphviz_chart(path_dot(steps), width="stretch")

    with tabs["Evidence"]:
        st.markdown(res.get("reasoning_summary") or "No reasoning was recorded.")
        if res.get("executed_sql"):
            st.markdown("**Query**")
            st.code(res["executed_sql"], language="sql", wrap_lines=True)
        clauses = evidence.get("standards", {}).get("clauses", [])
        if clauses:
            st.markdown("**Standards clauses found**")
            for clause in clauses:
                st.markdown(f":blue-badge[{clause['clause_id']}] {clause['clause_title']} ({clause['document_title']})")
        if evidence_ids:
            st.markdown("**Records retrieved**")
            st.markdown(" ".join(f"`{item}`" for item in evidence_ids))


def ask(question: str) -> None:
    st.session_state["preset_question"] = question


# --- Sidebar ---
with st.sidebar:
    dataset = st.selectbox(
        "Dataset",
        options=DATASET_KEYS,
        format_func={"synthetic": "Synthetic bank (invented)", "gitlab": GITLAB.label}.get,
    )
    is_gitlab = dataset == "gitlab"
    selected_role = st.selectbox("View as", options=settings.roles, format_func=str.capitalize)
    st.caption("This data is public, so roles only affect the audit log." if is_gitlab else ROLE_NOTES[selected_role])

# Each dataset and role has its own history: answers given to an architect can contain fields that
# are masked for other roles, so they must not stay visible after a role switch.
messages = st.session_state.setdefault("messages_by_role", {}).setdefault((dataset, selected_role), [])

with st.sidebar:
    st.button("New conversation", icon=":material/add_comment:", on_click=messages.clear,
              disabled=not messages, width="stretch")
    st.divider()
    if llm_is_ready():
        st.markdown(":green-badge[:material/check_circle: Language model connected]")
    else:
        st.markdown(":orange-badge[:material/warning: Language model offline]")
        st.caption("Answers use simple keyword rules and plain lists until it is back.")
    st.caption(f"Model: {settings.llm_model.split('/')[-1]}")
    if not is_gitlab:
        st.caption(f"Dates are judged as of {settings.as_of_date}.")

# --- Header ---
counts = overview_counts(dataset)
facts_html = "".join(f"<div><dt>{name}</dt><dd>{value:,}</dd></div>" for name, value in counts["facts"])
intro = (
    "Ask about the services that run GitLab.com, who owns them, and what depends on what." if is_gitlab
    else "Ask about applications, what depends on what, and the standards they follow."
)
st.html(
    f"<header class='aka-hero'><div><h1>Architecture Knowledge Assistant</h1><p>{intro} Every answer shows its evidence.</p>"
    f"</div><dl class='aka-facts'>{facts_html}</dl></header>"
)
if is_gitlab:
    st.info(
        "**REAL PUBLIC DATA** from GitLab's [service catalog](https://gitlab.com/gitlab-com/runbooks) "
        "(MIT licensed, pinned snapshot). GitLab declares dependencies for only some services. "
        "This project is not affiliated with GitLab.",
        icon=":material/public:",
    )
else:
    st.warning(
        "**PROTOTYPE ON SYNTHETIC DATA.** All applications, owners, dependencies and standards are invented. "
        "Have a person review answers before acting on them.",
        icon=":material/science:",
    )

VIEWS = {"Assistant": ":material/forum:", "Overview": ":material/bar_chart:", "Audit log": ":material/history:"}
view = st.segmented_control(
    "View", options=list(VIEWS), default="Assistant", format_func=lambda name: f"{VIEWS[name]} {name}",
    label_visibility="collapsed", key="view",
) or "Assistant"

# --- Assistant ---
if view == "Assistant":
    typed = st.chat_input("Ask about services, owners or dependencies" if is_gitlab
                          else "Ask about applications, dependencies, technologies or standards")
    question = st.session_state.pop("preset_question", None) or typed

    if not messages and not question:
        st.subheader("Try a question")
        columns = st.columns(2)
        for number, (example, icon) in enumerate(EXAMPLES[dataset]):
            columns[number % 2].button(
                example, icon=f":material/{icon}:", key=f"example_{dataset}_{number}",
                on_click=ask, args=(example,), width="stretch",
            )

    for message in messages:
        with st.chat_message(message["role"], avatar=message["avatar"]):
            if "response" in message:
                render_response(message["response"])
            else:
                st.markdown(message["content"])

    if question:
        messages.append({"role": "user", "avatar": ":material/person:", "content": question})
        with st.chat_message("user", avatar=":material/person:"):
            st.markdown(question)
        with st.chat_message("assistant", avatar=":material/account_tree:"):
            with st.spinner("Looking through the repository"):
                response = get_pipeline(dataset).process(question, role=selected_role)
        messages.append({"role": "assistant", "avatar": ":material/account_tree:", "response": response})
        st.rerun()  # draw the answer from history, so the sidebar also knows the conversation has started

# --- Overview ---
elif view == "Overview":
    for column, (title, rows) in zip(st.columns(2, gap="large"), counts["charts"]):
        with column:
            bar_chart(title, rows)

    if not is_gitlab:
        st.subheader("Standards")
        for path in sorted(settings.get_standards_dir().glob("*.md")):
            text = path.read_text(encoding="utf-8")
            heading = re.search(r"^#\s+(.+)$", text, re.M)
            with st.expander(heading.group(1) if heading else path.stem, icon=":material/description:"):
                st.markdown(re.sub(r"^#\s+.+\n", "", text, count=1))
    st.subheader("Database schema")
    with st.expander("Tables and columns the assistant can query", icon=":material/table:"):
        st.code(GITLAB_SCHEMA if is_gitlab else get_schema_for_prompt(), language="markdown", wrap_lines=True)

# --- Audit log (architect only) ---
elif selected_role != "architect":
    st.error(
        f"Only the architect role can open the audit log. You are viewing as {selected_role}.",
        icon=":material/lock:",
    )
else:
    try:
        logs = governance_layer.get_audit_logs(role=selected_role, limit=50)
    except (sqlite3.Error, PermissionError) as error:
        st.error(f"The audit log could not be read: {error}")
        logs = None
    if logs == []:
        st.info("No questions have been logged yet.")
    elif logs:
        st.caption(f"The last {len(logs)} questions, newest first. Both datasets share this log.")
        table = pd.DataFrame(logs)
        table["timestamp"] = pd.to_datetime(table["timestamp"], utc=True, errors="coerce")
        table["latency_ms"] = table["latency_ms"] / 1000
        table["refusal_flag"] = table["refusal_flag"].astype(bool)
        table["route"] = table["route"].map(lambda route: ROUTES.get(route, (route,))[0])
        st.dataframe(
            table,
            column_order=["timestamp", "role", "question", "route", "refusal_flag", "latency_ms", "answer_text"],
            column_config={
                "timestamp": st.column_config.DatetimeColumn("Time (UTC)", format="D MMM, HH:mm", width=120),
                "role": st.column_config.TextColumn("Role", width="small"),
                "question": st.column_config.TextColumn("Question", width=330),
                "route": st.column_config.TextColumn("Answered by", width=160),
                "refusal_flag": st.column_config.CheckboxColumn("Declined", width="small"),
                "latency_ms": st.column_config.NumberColumn("Seconds", format="%.1f", width="small"),
                "answer_text": "Answer",
            },
            hide_index=True, width="stretch", height=520,
        )
