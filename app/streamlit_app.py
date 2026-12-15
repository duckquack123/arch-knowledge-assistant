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
from aka.pipeline import pipeline

st.set_page_config(
    page_title="Architecture Knowledge Assistant (AKA)",
    page_icon="🏛️",
    layout="wide",
)

# Header & Prototype Warning Banner
st.title("🏛️ Architecture Knowledge Assistant (AKA)")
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
for ex in example_prompts:
    if st.sidebar.button(ex, key=f"ex_{ex[:20]}"):
        st.session_state["user_input_preset"] = ex


def render_impact_graph(root_app_name: str, root_app_id: str, impacted_apps: list, dependency_edges: list):
    """Draw a clean dependency impact subgraph color-coded by lifecycle status."""
    if not impacted_apps:
        st.info("No downstream dependents to visualize.")
        return

    # Limit visualization to top 25 dependents for visual clarity
    display_apps = impacted_apps[:25]
    display_ids = {a["id"] for a in display_apps} | {root_app_id}

    G = nx.DiGraph()
    G.add_node(root_app_id, name=root_app_name, lifecycle="Root", is_root=True)

    status_colors = {
        "Adopt": "#2ecc71",       # Green
        "Hold": "#f1c40f",        # Yellow/Gold
        "Retire": "#e67e22",      # Orange
        "End-of-Life": "#e74c3c",  # Red
        "Root": "#3498db",        # Blue
    }

    for app in display_apps:
        G.add_node(app["id"], name=app["name"], lifecycle=app.get("lifecycle_status", "Adopt"), is_root=False)

    for edge in dependency_edges:
        dep = edge.get("dependent_app_id")
        relies = edge.get("relies_on_app_id")
        if dep in display_ids and relies in display_ids:
            # dep depends on relies (arrow: dep -> relies)
            G.add_edge(dep, relies)

    # Ensure all display nodes are connected to root if no direct edge in sample
    for nid in display_ids:
        if nid != root_app_id and not nx.has_path(G, nid, root_app_id):
            G.add_edge(nid, root_app_id)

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


# Main Interface Tabs
tab_chat, tab_audit, tab_catalog = st.tabs(["💬 Assistant Chat", "📜 Audit Log", "📚 Architecture Catalog"])

# --- Tab 1: Chat Interface ---
with tab_chat:
    if "messages" not in st.session_state:
        st.session_state["messages"] = []

    # Display chat history
    for msg in st.session_state["messages"]:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])
            if "evidence_data" in msg:
                ev = msg["evidence_data"]
                with st.expander(f"🔍 Evidence & Execution Trace ({ev.get('route', 'unknown').upper()}) — {ev.get('latency_ms', 0)} ms"):
                    st.markdown(f"**Route Selected:** `{ev.get('route')}`")
                    st.markdown(f"**Reasoning:** {ev.get('reasoning_summary', 'N/A')}")
                    if ev.get("executed_sql"):
                        st.markdown("**Executed SQL Query:**")
                        st.code(ev["executed_sql"], language="sql")
                    if ev.get("evidence_ids"):
                        st.markdown(f"**Evidence IDs Cited ({len(ev['evidence_ids'])}):** `{', '.join(ev['evidence_ids'])}`")
                    if "standards" in ev.get("evidence", {}):
                        clauses = ev["evidence"]["standards"].get("clauses", [])
                        if clauses:
                            st.markdown(f"**Retrieved Standards Clauses ({len(clauses)}):**")
                            for c in clauses:
                                st.markdown(f"- **[{c['clause_id']}] {c['clause_title']}** ({c['document_title']}) - *Score: {c.get('score')}*")
                    if "downstream_impact" in ev.get("evidence", {}):
                        imp = ev["evidence"]["downstream_impact"]
                        if imp.get("impacted_applications"):
                            st.markdown(f"**Impacted Dependents Visualization ({imp.get('total_impacted_dependents')} total):**")
                            render_impact_graph(
                                root_app_name=imp.get("root_app_name", "Target"),
                                root_app_id=imp.get("root_app_id", ""),
                                impacted_apps=imp.get("impacted_applications", []),
                                dependency_edges=imp.get("dependency_edges", []),
                            )

    # Chat input
    user_query = st.chat_input("Ask a question about applications, dependencies, technologies, or architecture standards...")
    preset = st.session_state.pop("user_input_preset", None)
    query_to_run = preset or user_query

    if query_to_run:
        # User message
        st.session_state["messages"].append({"role": "user", "content": query_to_run})
        with st.chat_message("user"):
            st.markdown(query_to_run)

        # Assistant thinking & processing
        with st.chat_message("assistant"):
            with st.spinner(f"Analyzing architecture repository as [{selected_role}]..."):
                response = pipeline.process(query_to_run, role=selected_role)

            st.markdown(response["answer"])

            # Render expandable evidence drawer
            with st.expander(f"🔍 Evidence & Execution Trace ({response['route'].upper()}) — {response['latency_ms']} ms"):
                st.markdown(f"**Route Selected:** `{response['route']}`")
                st.markdown(f"**Reasoning:** {response.get('reasoning_summary', 'N/A')}")
                if response.get("executed_sql"):
                    st.markdown("**Executed SQL Query:**")
                    st.code(response["executed_sql"], language="sql")
                if response.get("evidence_ids"):
                    st.markdown(f"**Evidence IDs Cited ({len(response['evidence_ids'])}):** `{', '.join(response['evidence_ids'])}`")
                if "standards" in response.get("evidence", {}):
                    clauses = response["evidence"]["standards"].get("clauses", [])
                    if clauses:
                        st.markdown(f"**Retrieved Standards Clauses ({len(clauses)}):**")
                        for c in clauses:
                            st.markdown(f"- **[{c['clause_id']}] {c['clause_title']}** ({c['document_title']}) - *Score: {c.get('score')}*")
                if "downstream_impact" in response.get("evidence", {}):
                    imp = response["evidence"]["downstream_impact"]
                    if imp.get("impacted_applications"):
                        st.markdown(f"**Impacted Dependents Visualization ({imp.get('total_impacted_dependents')} total):**")
                        render_impact_graph(
                            root_app_name=imp.get("root_app_name", "Target"),
                            root_app_id=imp.get("root_app_id", ""),
                            impacted_apps=imp.get("impacted_applications", []),
                            dependency_edges=imp.get("dependency_edges", []),
                        )

            # Save in history
            st.session_state["messages"].append({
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
        st.code(get_schema_for_prompt(), language="markdown")
    with col2:
        st.markdown("### Standards Documents Indexed")
        standards_dir = settings.get_standards_dir()
        if standards_dir.exists():
            for f in sorted(standards_dir.glob("*.md")):
                st.markdown(f"- 📄 `{f.name}`")
        else:
            st.info("Standards directory not found.")

st.markdown("---")
st.markdown(
    "<div style='text-align: center; color: #888888; font-size: 0.85em;'>"
    "Architecture Knowledge Assistant (AKA) Prototype | Synthetic Data Repository | "
    "Answers require human review under enterprise architecture governance."
    "</div>",
    unsafe_allow_html=True,
)

