"""End-to-end orchestration pipeline for Architecture Knowledge Assistant (AKA)."""
import logging
import re
import time
from typing import Any, Dict, List, Optional

from aka.answer import AnswerSynthesizer
from aka.config import settings
from aka.datasets import SYNTHETIC, DatasetProfile
from aka.governance import governance_layer
from aka.graph_tool import GraphTool
from aka.rag_tool import RAGTool
from aka.router import Router, RouterOutput, ToolCall, router
from aka.sql_tool import SQLTool
from aka.standards import uncheckable_clauses
from aka.tracing import traceable

logger = logging.getLogger(__name__)


def asks_direct_only(question: str) -> bool:
    """True for "what does X directly depend on", False for "directly or indirectly"."""
    q = question.lower()
    return bool(re.search(r"\b(direct|directly|immediate)\b", q)) and not re.search(
        r"\b(indirect|indirectly|transitive|transitively)\b", q
    )


class ArchitecturePipeline:
    def __init__(
        self,
        graph_tool: Optional[GraphTool] = None,
        sql_tool: Optional[SQLTool] = None,
        rag_tool: Optional[RAGTool] = None,
        router: Router = router,
        profile: DatasetProfile = SYNTHETIC,
    ):
        self.profile = profile
        self.governance = governance_layer
        self.router = router
        self.graph_tool = graph_tool or GraphTool()
        self.sql_tool = sql_tool or SQLTool()
        self.rag_tool = rag_tool or (RAGTool() if profile.has_standards else None)
        self.synthesizer = AnswerSynthesizer(profile)

    @traceable("aka_question")
    def process(self, question: str, role: str = "architect") -> Dict[str, Any]:
        """Execute complete query lifecycle: Governance -> Router -> Tools -> Synthesis -> Audit."""
        start_time = time.time()
        role = role.lower() if role and role.lower() in settings.roles else "viewer"

        # 1. Pre-execution Governance Check
        denied_check = (
            self.governance.check_access_intent(question, role=role) if self.profile.has_restricted_fields else None
        )
        # The audit log is shared by all datasets
        audit_question = question if self.profile is SYNTHETIC else f"[{self.profile.key}] {question}"
        if denied_check:
            latency_ms = round((time.time() - start_time) * 1000, 2)
            self.governance.record_audit(
                role=role,
                question=audit_question,
                route="access_denied",
                tools_called=[],
                generated_sql="",
                evidence_ids=[],
                answer_text=denied_check["message"],
                refusal_flag=True,
                latency_ms=latency_ms,
            )
            return {
                "question": question,
                "role": role,
                "route": "access_denied",
                "reasoning_summary": denied_check["message"],
                "tools_called": [],
                "generated_sql": "",
                "executed_sql": "",
                "evidence_ids": [],
                "evidence": {},
                "answer": denied_check["message"],
                "refusal_flag": True,
                "latency_ms": latency_ms,
                "llm_usage": {"router": "not_called", "answer": "deterministic"},
            }

        # 2. Router Decision
        not_recorded, sql_only = self.profile.not_recorded_pattern, self.profile.sql_pattern
        if not_recorded and re.search(not_recorded, question, re.I):
            route_decision = RouterOutput(
                route="not_recorded", reasoning_summary="The dataset has no such field.", source="rule"
            )
        elif sql_only and re.search(sql_only, question, re.I):
            route_decision = RouterOutput(
                route="sql",
                tools=[ToolCall(name="sql_query", args={"question": question})],
                reasoning_summary="The question filters on a field recorded in the inventory.",
                source="rule",
            )
        else:
            route_decision = self.router.route_query(question)
        route = route_decision.route
        if route == "graph" and route_decision.tools and route_decision.tools[0].name not in self.profile.graph_tools:
            route = "not_recorded"
        if route in ("rag", "hybrid") and not self.profile.has_standards:
            route = "not_recorded"
        reasoning = route_decision.reasoning_summary

        tools_called: List[Dict[str, Any]] = []
        raw_evidence: Dict[str, Any] = {}
        generated_sql = ""
        executed_sql = ""
        refusal_flag = False
        access_denied_message = None

        # 3. Tool Execution
        if route in ("out_of_scope", "not_recorded"):
            refusal_flag = True

        elif route == "rag":
            top_k = 5
            for tc in route_decision.tools:
                if tc.name == "search_standards":
                    top_k = tc.args.get("top_k", 5)
                    break
            rag_result = self.rag_tool.search_standards(question, top_k=top_k)
            tools_called.append({"name": "search_standards", "args": {"query": question, "top_k": top_k}})
            raw_evidence["standards"] = rag_result

        elif route == "sql":
            sql_res = self.sql_tool.execute_sql(question, role=role)
            tools_called.append({"name": "sql_query", "args": {"question": question}})
            generated_sql = sql_res.get("generated_sql", "")
            executed_sql = sql_res.get("executed_sql", "")
            raw_evidence["sql_result"] = sql_res

            if sql_res.get("status") == "access_denied":
                refusal_flag = True
                access_denied_message = sql_res.get("message")
            elif sql_res.get("status") == "refusal":
                refusal_flag = True

        elif route == "graph":
            # Determine specific graph tool
            tool_call = route_decision.tools[0] if route_decision.tools else None
            tool_name = tool_call.name if tool_call else "downstream_impact"
            tool_args = tool_call.args if tool_call else {"app": question}

            if tool_name in ("downstream_impact", "upstream_dependencies") and asks_direct_only(question):
                tool_args = {**tool_args, "depth": 1}

            # The router sometimes passes a technology ("Oracle 12c") to an application tool.
            # Look it up as a technology when no application has that name.
            if tool_name in ("downstream_impact", "upstream_dependencies"):
                target = str(tool_args.get("app") or "").strip()
                if (
                    "apps_by_technology" in self.profile.graph_tools
                    and len(target) >= 3
                    and self.graph_tool.resolve_app(target)["status"] == "not_found"
                    and self.graph_tool.apps_by_technology(target)["applications"]
                ):
                    tool_name, tool_args = "apps_by_technology", {"tech_name": target}

            if tool_name == "downstream_impact":
                app_target = tool_args.get("app", question)
                depth = tool_args.get("depth", None)
                graph_res = self.graph_tool.downstream_impact(app_target, depth=depth)
                tools_called.append({"name": "downstream_impact", "args": {"app": app_target, "depth": depth}})
                raw_evidence["downstream_impact"] = graph_res

            elif tool_name == "upstream_dependencies":
                app_target = tool_args.get("app", question)
                depth = tool_args.get("depth", None)
                graph_res = self.graph_tool.upstream_dependencies(app_target, depth=depth)
                tools_called.append({"name": "upstream_dependencies", "args": {"app": app_target, "depth": depth}})
                raw_evidence["upstream_dependencies"] = graph_res

            elif tool_name == "lifecycle_risk":
                # For viewer, lifecycle_risk masks criticality tiers
                # The router sometimes adds "Retire" to questions about end-of-life in general
                asked_retiring = "retir" in question.lower()
                status = "Retire" if asked_retiring and str(tool_args.get("status") or "").lower() == "retire" else None
                graph_res = self.graph_tool.lifecycle_risk(role=role, status=status)
                tools_called.append({"name": "lifecycle_risk", "args": {"role": role, "status": status}})
                raw_evidence["lifecycle_risk"] = graph_res

            elif tool_name == "shortest_dependency_path":
                src = tool_args.get("source_app", "")
                tgt = tool_args.get("target_app", "")
                graph_res = self.graph_tool.shortest_dependency_path(src, tgt)
                tools_called.append({"name": "shortest_dependency_path", "args": {"source_app": src, "target_app": tgt}})
                raw_evidence["shortest_dependency_path"] = graph_res

            elif tool_name == "apps_by_technology":
                tech = tool_args.get("tech_name", question)
                graph_res = self.graph_tool.apps_by_technology(tech)
                tools_called.append({"name": "apps_by_technology", "args": {"tech_name": tech}})
                raw_evidence["apps_by_technology"] = graph_res

            else:
                # Fallback to downstream impact
                graph_res = self.graph_tool.downstream_impact(question)
                tools_called.append({"name": "downstream_impact", "args": {"app": question}})
                raw_evidence["downstream_impact"] = graph_res

        elif route == "hybrid":
            # Requirement 7: For hybrid questions, run search_standards first and pass retrieved clause text into text-to-SQL
            rag_res = self.rag_tool.search_standards(question, top_k=3)
            tools_called.append({"name": "search_standards", "args": {"query": question, "top_k": 3}})
            raw_evidence["standards"] = rag_res

            context_clauses = ""
            for c in rag_res.get("clauses", []):
                context_clauses += f"[{c['clause_id']}] {c['clause_title']}:\n{c['body']}\n\n"

            not_checkable = uncheckable_clauses(question)
            if not_checkable:
                sql_res = {"status": "not_checkable", "clauses_not_checkable": not_checkable, "rows": []}
            else:
                sql_res = self.sql_tool.execute_sql(question, role=role, context_clause=context_clauses)
                tools_called.append({"name": "sql_query", "args": {"question": question}})
            generated_sql = sql_res.get("generated_sql", "")
            executed_sql = sql_res.get("executed_sql", "")
            raw_evidence["sql_result"] = sql_res

            if sql_res.get("status") == "access_denied":
                refusal_flag = True
                access_denied_message = sql_res.get("message")
            elif sql_res.get("status") == "refusal":
                refusal_flag = True

        # 4. Data Layer Sanitization
        sanitized_evidence = self.governance.sanitize_evidence(raw_evidence, role=role)

        # 5. Extract Evidence IDs
        evidence_ids: List[str] = []
        for val in sanitized_evidence.values():
            if isinstance(val, dict) and "evidence_ids" in val:
                evidence_ids.extend(val["evidence_ids"])
        evidence_ids = sorted(list(set(evidence_ids)))

        # 6. Answer Synthesis
        answer, answer_source = self.synthesizer.synthesize(
            question=question,
            route=route,
            evidence=sanitized_evidence,
            access_denied_message=access_denied_message,
        )

        if "I could not find this in the repository." in answer:
            refusal_flag = True

        latency_ms = round((time.time() - start_time) * 1000, 2)

        # 7. Record in Audit Log
        self.governance.record_audit(
            role=role,
            question=audit_question,
            route=route,
            tools_called=tools_called,
            generated_sql=generated_sql,
            evidence_ids=evidence_ids,
            answer_text=answer,
            refusal_flag=refusal_flag,
            latency_ms=latency_ms,
        )

        return {
            "question": question,
            "role": role,
            "route": route,
            "reasoning_summary": reasoning,
            "tools_called": tools_called,
            "generated_sql": generated_sql,
            "executed_sql": executed_sql,
            "evidence_ids": evidence_ids,
            "evidence": sanitized_evidence,
            "answer": answer,
            "refusal_flag": refusal_flag,
            "latency_ms": latency_ms,
            "llm_usage": {"router": route_decision.source, "answer": answer_source},
        }


# Global singleton
pipeline = ArchitecturePipeline()

