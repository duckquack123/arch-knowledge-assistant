"""Governance, Role-Based Access Control (RBAC), Data Masking, and Audit Logging."""
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Optional, Set

from aka.config import settings
from aka.db import get_connection

logger = logging.getLogger(__name__)

# Permitted roles and their access boundaries
ROLE_PERMISSIONS: Dict[str, Dict[str, Any]] = {
    "architect": {
        "can_view_owner_email": True,
        "can_view_owner_name": True,
        "can_view_criticality": True,
        "can_view_audit_log": True,
    },
    "analyst": {
        "can_view_owner_email": False,
        "can_view_owner_name": True,
        "can_view_criticality": True,
        "can_view_audit_log": False,
    },
    "viewer": {
        "can_view_owner_email": False,
        "can_view_owner_name": False,
        "can_view_criticality": False,
        "can_view_audit_log": False,
    },
}

RESTRICTED_KEYWORDS: Dict[str, Set[str]] = {
    "analyst": {"owner_email", "email address", "contact email", "email"},
    "viewer": {
        "owner_email", "email address", "contact email", "email",
        "owner_name", "owner name", "application owner", "who owns", "point of contact",
        "criticality", "tier 1", "tier 2", "tier 3", "tier 4", "tier ranking"
    },
}


class GovernanceLayer:
    def __init__(self, db_path: Optional[Path] = None, jsonl_path: Optional[Path] = None):
        self.db_path = db_path or settings.get_db_path()
        self.jsonl_path = jsonl_path or settings.get_audit_log_path()
        self.jsonl_path.parent.mkdir(parents=True, exist_ok=True)

    def check_access_intent(self, question: str, role: str) -> Optional[Dict[str, Any]]:
        """Pre-execution intent check: detect if a restricted role asks directly for masked fields."""
        if role not in ROLE_PERMISSIONS:
            role = "viewer"

        q_lower = question.lower()
        keywords = RESTRICTED_KEYWORDS.get(role, set())

        for kw in keywords:
            # Check for keyword intent in question
            if kw in q_lower:
                # Provide a clear, honest access-denied refusal
                denied_message = (
                    f"Access Denied: The requested information relates to restricted field '{kw}', "
                    f"which is not accessible to users with the '{role}' role."
                )
                return {
                    "refusal_flag": True,
                    "reason": "access_denied",
                    "field": kw,
                    "role": role,
                    "message": denied_message,
                }
        return None

    def sanitize_evidence(self, evidence: Any, role: str) -> Any:
        """Deep sanitization of tool outputs to ensure no masked fields leak to unauthorized roles."""
        perms = ROLE_PERMISSIONS.get(role, ROLE_PERMISSIONS["viewer"])

        if isinstance(evidence, dict):
            sanitized = {}
            for k, v in evidence.items():
                k_lower = k.lower()
                if k_lower == "owner_email" and not perms["can_view_owner_email"]:
                    sanitized[k] = "[REDACTED]"
                elif k_lower == "owner_name" and not perms["can_view_owner_name"]:
                    sanitized[k] = "[REDACTED]"
                elif k_lower == "criticality" and not perms["can_view_criticality"]:
                    sanitized[k] = "[REDACTED]"
                else:
                    sanitized[k] = self.sanitize_evidence(v, role)
            return sanitized
        elif isinstance(evidence, list):
            return [self.sanitize_evidence(item, role) for item in evidence]
        return evidence

    def record_audit(
        self,
        role: str,
        question: str,
        route: str,
        tools_called: List[Dict[str, Any]],
        generated_sql: Optional[str],
        evidence_ids: List[str],
        answer_text: str,
        refusal_flag: bool,
        latency_ms: float,
        model_name: Optional[str] = None,
    ) -> None:
        """Record query lifecycle in SQLite audit_log and JSONL file."""
        now_iso = datetime.now(timezone.utc).isoformat()
        model = model_name or settings.llm_model

        audit_entry = {
            "timestamp": now_iso,
            "role": role,
            "question": question,
            "route": route,
            "tools_called": tools_called,
            "generated_sql": generated_sql or "",
            "evidence_ids": evidence_ids,
            "answer_text": answer_text,
            "refusal_flag": refusal_flag,
            "latency_ms": latency_ms,
            "model_name": model,
        }

        # 1. Write to SQLite
        try:
            conn = get_connection(read_only=False, db_path=self.db_path)
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO audit_log (
                    timestamp, role, question, route, tools_called, generated_sql,
                    evidence_ids, answer_text, refusal_flag, latency_ms, model_name
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    now_iso,
                    role,
                    question,
                    route,
                    json.dumps(tools_called),
                    generated_sql or "",
                    json.dumps(evidence_ids),
                    answer_text,
                    1 if refusal_flag else 0,
                    latency_ms,
                    model,
                ),
            )
            conn.commit()
            conn.close()
        except Exception as e:
            logger.error(f"Failed to write to SQLite audit_log: {e}")

        # 2. Append to JSONL
        try:
            with open(self.jsonl_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(audit_entry) + "\n")
        except Exception as e:
            logger.error(f"Failed to append to audit log JSONL: {e}")

    def get_audit_logs(self, role: str, limit: int = 50) -> List[Dict[str, Any]]:
        """Fetch recent audit log records. Restricted to 'architect' role only."""
        if role != "architect":
            raise PermissionError(
                f"Access Denied: Audit log viewing is restricted to 'architect' role only (requested by '{role}')."
            )

        conn = get_connection(read_only=True, db_path=self.db_path)
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT id, timestamp, role, question, route, tools_called, generated_sql,
                   evidence_ids, answer_text, refusal_flag, latency_ms, model_name
            FROM audit_log
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        )
        rows = [dict(r) for r in cursor.fetchall()]
        conn.close()

        # Parse JSON fields
        for r in rows:
            try:
                r["tools_called"] = json.loads(r["tools_called"])
            except Exception:
                pass
            try:
                r["evidence_ids"] = json.loads(r["evidence_ids"])
            except Exception:
                pass
        return rows


# Global singleton
governance_layer = GovernanceLayer()

