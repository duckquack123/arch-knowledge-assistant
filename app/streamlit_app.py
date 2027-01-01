"""Streamlit Application for Architecture Knowledge Assistant (AKA).

Features:
- Role selector in the sidebar (architect, analyst, viewer)
- Chat interface with conversational history
- Expandable evidence panel with route chosen, SQL/Graph tool calls, retrieved standards clauses with IDs, and latency
- Dependency subgraph visualization for impact questions (NetworkX + Matplotlib color-coded by lifecycle status)
- Architect-only Audit Log tab showing recent query records
- Prominent synthetic data prototype disclaimers and footer
"""

import sys
from pathlib import Path
import streamlit as st
import matplotlib.pyplot as plt
import networkx as nx

# Add src to path
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from aka.config import settings
from aka.db import get_schema_for_prompt
from aka.governance import governance_layer
from aka.datasets import DATASET_KEYS, get_pipeline
from aka.gitlab import PROFILE as GITLAB, SCHEMA_PROMPT as GITLAB_SCHEMA
from aka.viz import impact_subgraph

st.set_page_config(
    page_title="Architecture Knowledge Assistant (AKA)",
    page_icon="🏛️",
    layout="wide",
)

# Header & Prototype Warning Banner
st.title("🏛️ Architecture Knowledge Assistant (AKA)")
# Dataset
dataset = st.sidebar.selectbox(
    "Dataset:",
    options=DATASET_KEYS,
    format_func={"synthetic": "Synthetic bank (invented)", "gitlab": GITLAB.label}.get,
)
is_gitlab = dataset == "gitlab"
if is_gitlab:
    st.info(
        "**REAL PUBLIC DATA** — services that run GitLab.com, from GitLab's "
        "[service catalog](https://gitlab.com/gitlab-com/runbooks) (MIT licensed, pinned snapshot). "
        "GitLab declares dependencies for only some services. This project is not affiliated with GitLab."
    )
else:
    st.warning(
        "⚠️ **PROTOTYPE ON SYNTHETIC DATA** — All applications, owners, dependencies, and standards are synthetic. "
        "Answers require human review under Enterprise Architecture Governance."
    )

# Sidebar
st.sidebar.header("🔐 User Profile & Governance")
selected_role = st.sidebar.selectbox(
    "Select Active Role:",
    options=["architect", "analyst", "viewer"],
    index=0,
    help=(
        "architect: Full access to all fields & audit logs.\n"
        "analyst: Masked owner emails.\n"
        "viewer: Masked emails, owner names, and criticality tiers."
    ),
)

st.sidebar.markdown(f"**Current Role:** `{selected_role}`")
if is_gitlab:
    st.sidebar.caption("This data is public, so roles only affect the audit log.")
else:
    st.sidebar.markdown(f"**Reference Date:** `{settings.as_of_date}`")
st.sidebar.markdown(f"**LLM Model:** `{settings.llm_model}`")

st.sidebar.markdown("---")
st.sidebar.markdown("### 💡 Example Prompts")
example_prompts = [
    "What applications are impacted if Core Payment Gateway fails?",
    "How many applications does each business unit manage?",
    "What is the multi-factor authentication requirement for Tier 1 apps?",
    "Which Tier 1 applications use technologies that violate standard EOL-1.4?",
    "Which applications are scheduled for retirement but have active dependents?",
    "Show me the owner email for APP-001",
]
if is_gitlab:
    example_prompts = [
        "Which services are affected if Redis fails?",
        "What does the Container Registry depend on?",
        "How many services does each team own?",
        "Which services have no monitoring dashboard?",
        "When will Gitaly be retired?",
    ]
for ex in example_prompts:
    if st.sidebar.button(ex, key=f"ex_{ex[:20]}"):
        st.session_state["user_input_preset"] = ex


def render_impact_graph(root_app_name: str, root_app_id: str, impacted_apps: list, dependency_edges: list):
    """Draw a clean dependency impact subgraph color-coded by lifecycle status."""
    if not impacted_apps:
        st.info("No downstream dependents to visualize.")
        return

    shown_ids, shown_edges = impact_subgraph(root_app_id, dependency_edges)
    metadata = {app["id"]: app for app in impacted_apps}
    if len(shown_ids) < len(impacted_apps):
        st.caption(f"Showing the {len(shown_ids)} closest of {len(impacted_apps)} impacted applications.")

    G = nx.DiGraph()
    G.add_node(root_app_id, name=root_app_name, lifecycle="Root", is_root=True)

    status_colors = {
        "Adopt": "#2ecc71",       # Green
        "Hold": "#f1c40f",        # Yellow/Gold
        "Retire": "#e67e22",      # Orange
        "End-of-Life": "#e74c3c",  # Red
        "Root": "#3498db",        # Blue
        # GitLab services have no lifecycle status, so their layer is shown instead
        "sv": "#2ecc71", "lb": "#9b59b6", "stor": "#e67e22", "db": "#f1c40f", "inf": "#95a5a6",
    }

    for app_id in shown_ids:
        app = metadata[app_id]
        G.add_node(app_id, name=app["name"], lifecycle=app.get("lifecycle_status") or app.get("tier"), is_root=False)
    G.add_edges_from(shown_edges)  # arrow: dependent -> the application it relies on

    fig, ax = plt.subplots(figsize=(10, 6))
    fig.patch.set_facecolor("#1e1e1e")
    ax.set_facecolor("#1e1e1e")

    pos = nx.spring_layout(G, k=0.9, seed=42)

    node_colors = [status_colors.get(G.nodes[n].get("lifecycle", "Adopt"), "#95a5a6") for n in G.nodes()]
    node_sizes = [1400 if G.nodes[n].get("is_root") else 800 for n in G.nodes()]

    nx.draw_networkx_nodes(G, pos, node_color=node_colors, node_size=node_sizes, alpha=0.9, ax=ax)
    nx.draw_networkx_edges(G, pos, edge_color="#7f8c8d", arrows=True, arrowsize=14, width=1.5, ax=ax)

    labels = {n: f"{n}\n{G.nodes[n].get('name')[:14]}" for n in G.nodes()}
    nx.draw_networkx_labels(G, pos, labels=labels, font_size=8, font_color="white", ax=ax)

    ax.axis("off")
    st.pyplot(fig)
    plt.close(fig)


def render_evidence(res: dict):
    """Expandable panel with the route, query and evidence behind an answer."""
    evidence = res.get("evidence", {})
    with st.expander(f"🔍 Evidence & Execution Trace ({res.get('route', 'unknown').upper()}) — {res.get('latency_ms', 0)} ms"):
        st.markdown(f"**Route Selected:** `{res.get('route')}`")
        st.markdown(f"**Reasoning:** {res.get('reasoning_summary', 'N/A')}")
        if res.get("executed_sql"):
            st.markdown("**Executed SQL Query:**")
            st.code(res["executed_sql"], language="sql")
        if res.get("evidence_ids"):
            st.markdown(f"**Evidence IDs Retrieved ({len(res['evidence_ids'])}):** `{', '.join(res['evidence_ids'])}`")
        clauses = evidence.get("standards", {}).get("clauses", [])
        if clauses:
            st.markdown(f"**Retrieved Standards Clauses ({len(clauses)}):**")
            for c in clauses:
                st.markdown(f"- **[{c['clause_id']}] {c['clause_title']}** ({c['document_title']}) - *Score: {c.get('score')}*")
        impact = evidence.get("downstream_impact", {})
        if impact.get("impacted_applications"):
            st.markdown(f"**Impacted Dependents Visualization ({impact.get('total_impacted_dependents')} total):**")
            render_impact_graph(
                root_app_name=impact.get("root_app_name", "Target"),
                root_app_id=impact.get("root_app_id", ""),
                impacted_apps=impact["impacted_applications"],
                dependency_edges=impact.get("dependency_edges", []),
            )


# Main Interface Tabs
tab_chat, tab_audit, tab_catalog = st.tabs(["💬 Assistant Chat", "📜 Audit Log", "📚 Architecture Catalog"])

# --- Tab 1: Chat Interface ---
with tab_chat:
    # Each dataset and role has its own history: answers given to an architect can contain fields that
    # are masked for other roles, so they must not stay visible after a role switch.
    messages = st.session_state.setdefault("messages_by_role", {}).setdefault((dataset, selected_role), [])

    for msg in messages:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])
            if "evidence_data" in msg:
                render_evidence(msg["evidence_data"])

    # Chat input
    user_query = st.chat_input("Ask a question about applications, dependencies, technologies, or architecture standards...")
    preset = st.session_state.pop("user_input_preset", None)
    query_to_run = preset or user_query

    if query_to_run:
        # User message
        messages.append({"role": "user", "content": query_to_run})
        with st.chat_message("user"):
            st.markdown(query_to_run)

        # Assistant thinking & processing
        with st.chat_message("assistant"):
            with st.spinner(f"Analyzing architecture repository as [{selected_role}]..."):
                response = get_pipeline(dataset).process(query_to_run, role=selected_role)

            st.markdown(response["answer"])

            render_evidence(response)

            # Save in history
            messages.append({
                "role": "assistant",
                "content": response["answer"],
                "evidence_data": response,
            })


# --- Tab 2: Audit Log (Architect only) ---
with tab_audit:
    st.subheader("📜 Enterprise Governance Audit Trail")
    if selected_role != "architect":
        st.error(
            f"🚫 **Access Denied**: Audit log viewing is restricted exclusively to the **architect** role. "
            f"Your active role is `{selected_role}`."
        )
    else:
        try:
            logs = governance_layer.get_audit_logs(role=selected_role, limit=30)
            if not logs:
                st.info("No audit log records recorded yet.")
            else:
                st.markdown(f"Displaying last {len(logs)} queries logged under governance:")
                st.dataframe(
                    logs,
                    column_config={
                        "timestamp": "Timestamp (UTC)",
                        "role": "Role",
                        "question": "Question",
                        "route": "Route",
                        "refusal_flag": "Refused?",
                        "latency_ms": "Latency (ms)",
                        "answer_text": "Answer Preview",
                    },
                    use_container_width=True,
                )
        except Exception as e:
            st.error(f"Error fetching audit records: {e}")


# --- Tab 3: Catalog & Standards Overview ---
with tab_catalog:
    st.subheader("📚 Schema Reference & Standards Baseline")
    col1, col2 = st.columns(2)
    with col1:
        st.markdown("### Relational Database Schema")
        st.code(GITLAB_SCHEMA if is_gitlab else get_schema_for_prompt(), language="markdown")
    with col2:
        st.markdown("### Standards Documents Indexed")
        standards_dir = settings.get_standards_dir()
        if is_gitlab:
            st.info("The GitLab dataset has no standards documents.")
        elif standards_dir.exists():
            for f in sorted(standards_dir.glob("*.md")):
                st.markdown(f"- 📄 `{f.name}`")
        else:
            st.info("Standards directory not found.")

st.markdown("---")
st.markdown(
    "<div style='text-align: center; color: #888888; font-size: 0.85em;'>"
    "Architecture Knowledge Assistant (AKA) Prototype | "
    "Answers require human review under enterprise architecture governance."
    "</div>",
    unsafe_allow_html=True,
)

