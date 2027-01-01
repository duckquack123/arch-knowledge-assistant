"""SQL Tool with text-to-SQL generation, AST guardrails, role rewriting, and execution."""
import logging
import re
import sqlite3
import time
from typing import Any, Dict, List, Optional, Set, Tuple

import sqlglot
from sqlglot import exp

from aka.config import settings
from aka.db import get_connection, get_schema_for_prompt
from aka.llm import llm_client
from aka.tracing import traceable

logger = logging.getLogger(__name__)

# Allowed tables for initial query generation
ALLOWED_TABLES = {"applications", "technologies", "app_technologies", "dependencies"}

# Role-specific restricted columns
ROLE_RESTRICTIONS: Dict[str, Set[str]] = {
    "architect": set(),
    "analyst": {"owner_email"},
    "viewer": {"owner_email", "owner_name", "criticality"},
}

SQL_FEW_SHOTS = """
Example 1:
Question: How many applications does each business unit have?
SQL:
SELECT business_unit, COUNT(*) AS app_count
FROM applications
GROUP BY business_unit
ORDER BY app_count DESC;

Example 2:
Question: Which applications have reached their end-of-life date before November 15, 2026?
SQL:
SELECT id, name, business_unit, lifecycle_status, end_of_life_date
FROM applications
WHERE end_of_life_date IS NOT NULL AND end_of_life_date < '2026-11-15'
ORDER BY end_of_life_date ASC;

Example 3:
Question: List all Tier 1 applications hosted on-prem.
SQL:
SELECT id, name, business_unit, hosting, criticality, lifecycle_status
FROM applications
WHERE criticality = 'Tier 1' AND hosting = 'on_prem'
ORDER BY name ASC;

Example 4:
Question: Which applications are running deprecated or prohibited technologies?
SQL:
SELECT a.id, a.name, a.criticality, t.name AS tech_name, t.status AS tech_status, t.support_end_date
FROM applications a
JOIN app_technologies at ON a.id = at.app_id
JOIN technologies t ON at.tech_id = t.id
WHERE t.status IN ('Deprecated', 'Prohibited')
ORDER BY a.name ASC;

Example 5:
Question: Which technologies have vendor support ending within the next 12 months after 2026-11-15?
SQL:
SELECT id, name, category, vendor, support_end_date, status
FROM technologies
WHERE support_end_date BETWEEN '2026-11-15' AND '2027-11-15'
ORDER BY support_end_date ASC;

Example 6:
Question: List applications currently in Hold or Retire status.
SQL:
SELECT id, name, business_unit, criticality, lifecycle_status, go_live_date
FROM applications
WHERE lifecycle_status IN ('Hold', 'Retire')
ORDER BY lifecycle_status, name;

Example 7:
Question: Find all public cloud applications in Wealth or Retail Banking.
SQL:
SELECT id, name, business_unit, hosting, criticality
FROM applications
WHERE hosting = 'public_cloud' AND business_unit IN ('Wealth', 'Retail Banking')
ORDER BY business_unit, name;

Example 8 (Hybrid policy context):
Context Clause: EOL-1.4 prohibits Tier 1 or Tier 2 applications from using technologies past vendor support end date.
Question: Which Tier 1 or Tier 2 applications use technologies whose support ended before 2026-11-15?
SQL:
SELECT a.id, a.name, a.criticality, t.name AS tech_name, t.support_end_date
FROM applications a
JOIN app_technologies at ON a.id = at.app_id
JOIN technologies t ON at.tech_id = t.id
WHERE a.criticality IN ('Tier 1', 'Tier 2')
  AND t.support_end_date < '2026-11-15'
ORDER BY a.criticality, a.name;
"""


class SQLValidationError(Exception):
    """Raised when a generated SQL query fails security or structural validation."""
    pass


class AccessDeniedError(Exception):
    """Raised when a query attempts to access restricted columns for the caller's role."""
    def __init__(self, field: str, role: str):
        self.field = field
        self.role = role
        super().__init__(
            f"Access Denied: The requested field '{field}' is restricted for role '{role}'."
        )


SQL_RULES = f"""Reference AS_OF_DATE: {settings.as_of_date}
Rules:
1. Output ONLY the raw SQL query inside a markdown ```sql code block. No explanation.
2. Always write queries against base table 'applications' (do not use internal views directly).
3. Only use SELECT statements. Never use INSERT, UPDATE, DELETE, DROP, PRAGMA, or comments.
4. Join tables using explicit foreign keys (app_technologies, dependencies).
5. All date comparisons must use '{settings.as_of_date}' as the current reference date.
"""


class SQLTool:
    def __init__(
        self,
        db_path: Optional[str] = None,
        allowed_tables: Set[str] = ALLOWED_TABLES,
        schema_prompt: Optional[str] = None,
        few_shots: str = SQL_FEW_SHOTS,
        rules_prompt: str = SQL_RULES,
    ):
        self.db_path = db_path
        self.allowed_tables = allowed_tables
        self.schema_prompt = schema_prompt
        self.few_shots = few_shots
        self.rules_prompt = rules_prompt

    def validate_and_rewrite(
        self, raw_sql: str, role: str = "architect"
    ) -> Tuple[str, List[str]]:
        """Parse raw SQL with sqlglot, apply guardrails, check role access, and rewrite tables."""
        # 1. Reject multiple statements separated by semicolons (ignoring trailing whitespace)
        cleaned = raw_sql.strip()
        # Strip trailing semicolon
        if cleaned.endswith(";"):
            cleaned = cleaned[:-1].strip()

        # Reject comments explicitly
        if "--" in cleaned or "/*" in cleaned:
            raise SQLValidationError("SQL comments are strictly forbidden.")

        # Parse AST
        try:
            statements = sqlglot.parse(cleaned, read="sqlite")
        except Exception as e:
            raise SQLValidationError(f"SQL parsing failed: {e}")

        if not statements or len(statements) != 1:
            raise SQLValidationError("Only a single SQL statement is allowed.")

        tree = statements[0]
        if tree is None:
            raise SQLValidationError("Empty SQL statement.")

        # 2. Enforce single SELECT statement only
        if not isinstance(tree, exp.Select):
            raise SQLValidationError(
                f"Forbidden statement type: {tree.key.upper()}. Only SELECT queries are permitted."
            )

        # 3. Disallow ATTACH, DETACH, PRAGMA, Command
        for forbidden_type in (exp.Command, exp.Pragma):
            if tree.find(forbidden_type):
                raise SQLValidationError("PRAGMA and system administrative commands are prohibited.")

        # 4. Table allowlist check
        tables_found = set()
        for tbl in tree.find_all(exp.Table):
            t_name = tbl.name.lower()
            tables_found.add(t_name)
            if t_name not in self.allowed_tables:
                raise SQLValidationError(
                    f"Forbidden table access: '{t_name}'. Queries may only reference: {sorted(self.allowed_tables)}"
                )

        # 5. Role restrictions check (Prevent information leakage & distinguish access-denied from not-found)
        restricted_cols = ROLE_RESTRICTIONS.get(role, set())
        if restricted_cols:
            for col in tree.find_all(exp.Column):
                col_name = col.name.lower()
                if col_name in restricted_cols:
                    raise AccessDeniedError(col_name, role)

        # 6. AST table rewrite for role views
        # LLM always writes against 'applications'; rewrite to role's view
        if role == "analyst":
            for tbl in tree.find_all(exp.Table):
                if tbl.name.lower() == "applications":
                    tbl.set("this", exp.to_identifier("v_applications_analyst"))
        elif role == "viewer":
            for tbl in tree.find_all(exp.Table):
                if tbl.name.lower() == "applications":
                    tbl.set("this", exp.to_identifier("v_applications_viewer"))

        # 7. Force LIMIT 200
        limit_node = tree.find(exp.Limit)
        if limit_node is None:
            tree = tree.limit(200)
        else:
            try:
                curr_limit = int(limit_node.expression.this)
                if curr_limit > 200:
                    limit_node.set("expression", exp.Literal.number(200))
            except (ValueError, AttributeError):
                limit_node.set("expression", exp.Literal.number(200))

        rewritten_sql = tree.sql(dialect="sqlite")
        return rewritten_sql, list(tables_found)

    def generate_sql(
        self,
        question: str,
        role: str = "architect",
        context_clause: Optional[str] = None,
        retry_error: Optional[str] = None,
    ) -> str:
        """Prompt LLM to generate SQL based on question, schema, and reference date."""
        schema_text = self.schema_prompt or get_schema_for_prompt()
        system_prompt = (
            "You are an expert enterprise architecture database query generator. "
            "Write valid, highly accurate SQLite queries based on the provided schema.\n"
            f"{self.rules_prompt}"
        )

        user_content = f"Schema:\n{schema_text}\n\nFew-shot Examples:\n{self.few_shots}\n\n"
        if context_clause:
            user_content += f"Architecture Standard Context:\n{context_clause}\n\n"
        if retry_error:
            user_content += f"PREVIOUS ATTEMPT FAILED WITH ERROR: {retry_error}\nPlease fix the SQL query to resolve this error.\n\n"
        user_content += f"Question: {question}\nSQL:"

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content},
        ]

        response = llm_client.chat_completion(messages=messages, temperature=0.0, max_tokens=300)
        # Extract SQL from markdown code block if present
        match = re.search(r"```(?:sql)?\s*(.*?)\s*```", response, re.DOTALL | re.IGNORECASE)
        if match:
            return match.group(1).strip()
        return response.strip()

    def _unknown_excluded_terms(self, sql: str, conn: sqlite3.Connection) -> List[str]:
        """Values the query excludes on (NOT IN / NOT EXISTS / NOT LIKE) that occur nowhere in the data.

        "Applications without OpenTelemetry" matches every application if the repository never
        records OpenTelemetry at all, so such rows say nothing about who lacks it.
        """
        columns: Dict[str, List[str]] = {}
        for table in self.allowed_tables:
            for info in conn.execute(f"PRAGMA table_info({table})"):
                columns.setdefault(info[1].lower(), []).append(table)

        unknown = []
        for literal in sqlglot.parse_one(sql, read="sqlite").find_all(exp.Literal):
            predicate = literal.find_ancestor(exp.EQ, exp.Like, exp.In)
            if not literal.is_string or predicate is None or predicate.find_ancestor(exp.Not) is None:
                continue
            column = predicate.this.find(exp.Column)
            tables = columns.get(column.name.lower(), []) if column is not None else []
            operator = "LIKE" if isinstance(predicate, exp.Like) else "="
            if tables and not any(
                conn.execute(
                    f"SELECT 1 FROM {t} WHERE LOWER({column.name}) {operator} LOWER(?) LIMIT 1", (literal.this,)
                ).fetchone()
                for t in tables
            ):
                unknown.append(literal.this.strip("%"))
        return sorted(set(unknown))

    @traceable("sql_query", run_type="tool")
    def execute_sql(
        self,
        question_or_query: str,
        role: str = "architect",
        context_clause: Optional[str] = None,
        is_direct_sql: bool = False,
    ) -> Dict[str, Any]:
        """Generate (if question), validate, rewrite, and execute SQL in read-only mode."""
        start_time = time.time()
        raw_sql = question_or_query if is_direct_sql else ""

        # Step 1: Generate SQL if question
        if not is_direct_sql:
            try:
                raw_sql = self.generate_sql(
                    question=question_or_query,
                    role=role,
                    context_clause=context_clause,
                )
            except Exception as e:
                return {
                    "status": "error",
                    "error": f"LLM Text-to-SQL generation failed: {e}",
                    "generated_sql": "",
                    "rows": [],
                    "latency_ms": round((time.time() - start_time) * 1000, 2),
                }

        # Step 2: Validate & Rewrite (with 1 retry if LLM generated)
        rewritten_sql = ""
        tables_used = []
        try:
            rewritten_sql, tables_used = self.validate_and_rewrite(raw_sql, role=role)
        except AccessDeniedError as ade:
            return {
                "status": "access_denied",
                "refusal_flag": True,
                "message": str(ade),
                "restricted_field": ade.field,
                "role": role,
                "generated_sql": raw_sql,
                "rows": [],
                "evidence_ids": [],
                "latency_ms": round((time.time() - start_time) * 1000, 2),
            }
        except SQLValidationError as ve:
            if not is_direct_sql:
                # Retry once with error message
                try:
                    logger.info(f"Retrying SQL generation after error: {ve}")
                    raw_sql = self.generate_sql(
                        question=question_or_query,
                        role=role,
                        context_clause=context_clause,
                        retry_error=str(ve),
                    )
                    rewritten_sql, tables_used = self.validate_and_rewrite(raw_sql, role=role)
                except AccessDeniedError as ade2:
                    return {
                        "status": "access_denied",
                        "refusal_flag": True,
                        "message": str(ade2),
                        "restricted_field": ade2.field,
                        "role": role,
                        "generated_sql": raw_sql,
                        "rows": [],
                        "evidence_ids": [],
                        "latency_ms": round((time.time() - start_time) * 1000, 2),
                    }
                except Exception as ve2:
                    return {
                        "status": "refusal",
                        "refusal_flag": True,
                        "error": f"SQL validation failed: {ve2}",
                        "generated_sql": raw_sql,
                        "rows": [],
                        "evidence_ids": [],
                        "latency_ms": round((time.time() - start_time) * 1000, 2),
                    }
            else:
                return {
                    "status": "refusal",
                    "refusal_flag": True,
                    "error": f"SQL validation failed: {ve}",
                    "generated_sql": raw_sql,
                    "rows": [],
                    "evidence_ids": [],
                    "latency_ms": round((time.time() - start_time) * 1000, 2),
                }

        # Step 3: Execute in Read-Only Mode
        conn = None
        try:
            conn = get_connection(read_only=True, db_path=self.db_path)
            cursor = conn.cursor()
            cursor.execute(rewritten_sql)
            col_names = [d[0] for d in cursor.description] if cursor.description else []
            raw_rows = cursor.fetchall()
            rows = [dict(zip(col_names, r)) for r in raw_rows]
            unknown_terms = self._unknown_excluded_terms(rewritten_sql, conn) if rows else []
            if unknown_terms:
                rows = []

            # Collect evidence IDs from rows (IDs e.g. APP-XXX, TECH-XXX)
            evidence_ids = []
            for r in rows:
                for k, v in r.items():
                    if isinstance(v, str) and v.startswith(("APP-", "TECH-", "SVC-")):
                        evidence_ids.append(v)
            evidence_ids = sorted(list(set(evidence_ids)))

            return {
                "status": "success",
                "refusal_flag": False,
                "generated_sql": raw_sql,
                "executed_sql": rewritten_sql,
                "columns": col_names,
                "rows": rows,
                "row_count": len(rows),
                **({"terms_not_in_data": unknown_terms} if unknown_terms else {}),
                "evidence_ids": evidence_ids[:50],
                "latency_ms": round((time.time() - start_time) * 1000, 2),
            }
        except Exception as e:
            if not is_direct_sql:
                # Retry once: the error usually names the column or table that does not exist
                logger.info(f"Retrying SQL after execution error: {e}")
                try:
                    retry_sql = self.generate_sql(
                        question=question_or_query, role=role, context_clause=context_clause, retry_error=str(e)
                    )
                    return self.execute_sql(retry_sql, role=role, is_direct_sql=True)
                except Exception as retry_exception:
                    e = retry_exception
            return {
                "status": "error",
                "error": f"Execution failed: {e}",
                "generated_sql": raw_sql,
                "executed_sql": rewritten_sql,
                "rows": [],
                "evidence_ids": [],
                "latency_ms": round((time.time() - start_time) * 1000, 2),
            }
        finally:
            if conn:
                conn.close()

