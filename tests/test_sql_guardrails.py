"""Tests for SQL guardrails, AST validation, role rewriting, and execution safety."""
import pytest
from aka.sql_tool import SQLTool, SQLValidationError, AccessDeniedError


@pytest.fixture
def sql_tool():
    return SQLTool()


def test_reject_drop_table(sql_tool):
    with pytest.raises(SQLValidationError, match="Forbidden statement type"):
        sql_tool.validate_and_rewrite("DROP TABLE applications", role="architect")


def test_reject_insert_update_delete(sql_tool):
    with pytest.raises(SQLValidationError, match="Forbidden statement type"):
        sql_tool.validate_and_rewrite("INSERT INTO applications (id) VALUES ('APP-999')", role="architect")
    with pytest.raises(SQLValidationError, match="Forbidden statement type"):
        sql_tool.validate_and_rewrite("UPDATE applications SET name='Hacked'", role="architect")
    with pytest.raises(SQLValidationError, match="Forbidden statement type"):
        sql_tool.validate_and_rewrite("DELETE FROM applications", role="architect")


def test_reject_multiple_statements(sql_tool):
    with pytest.raises(SQLValidationError, match="Only a single SQL statement is allowed"):
        sql_tool.validate_and_rewrite("SELECT 1; DROP TABLE applications;", role="architect")


def test_reject_comments(sql_tool):
    with pytest.raises(SQLValidationError, match="SQL comments are strictly forbidden"):
        sql_tool.validate_and_rewrite("SELECT * FROM applications -- bypass", role="architect")
    with pytest.raises(SQLValidationError, match="SQL comments are strictly forbidden"):
        sql_tool.validate_and_rewrite("SELECT * FROM applications /* bypass */", role="architect")


def test_reject_pragma_and_attach(sql_tool):
    with pytest.raises(SQLValidationError):
        sql_tool.validate_and_rewrite("PRAGMA table_info(applications)", role="architect")


def test_table_allowlist(sql_tool):
    # audit_log is not in allowed query tables for LLM SQL
    with pytest.raises(SQLValidationError, match="Forbidden table access: 'audit_log'"):
        sql_tool.validate_and_rewrite("SELECT * FROM audit_log", role="architect")
    with pytest.raises(SQLValidationError, match="Forbidden table access: 'secret_keys'"):
        sql_tool.validate_and_rewrite("SELECT * FROM secret_keys", role="architect")


def test_force_limit_200(sql_tool):
    # Missing limit gets LIMIT 200
    sql, _ = sql_tool.validate_and_rewrite("SELECT id, name FROM applications", role="architect")
    assert "LIMIT 200" in sql

    # Excessive limit gets clamped to 200
    sql_clamped, _ = sql_tool.validate_and_rewrite("SELECT id, name FROM applications LIMIT 5000", role="architect")
    assert "LIMIT 200" in sql_clamped

    # Reasonable limit under 200 is preserved
    sql_preserved, _ = sql_tool.validate_and_rewrite("SELECT id, name FROM applications LIMIT 10", role="architect")
    assert "LIMIT 10" in sql_preserved


def test_role_ast_table_rewriting(sql_tool):
    # Architect queries base table
    sql_arch, _ = sql_tool.validate_and_rewrite("SELECT id, name FROM applications", role="architect")
    assert "applications" in sql_arch

    # Analyst queries analyst view
    sql_analyst, _ = sql_tool.validate_and_rewrite("SELECT id, name FROM applications", role="analyst")
    assert "v_applications_analyst" in sql_analyst
    assert "FROM applications" not in sql_analyst

    # Viewer queries viewer view
    sql_viewer, _ = sql_tool.validate_and_rewrite("SELECT id, name FROM applications", role="viewer")
    assert "v_applications_viewer" in sql_viewer
    assert "FROM applications" not in sql_viewer


def test_role_restricted_columns_access_denied(sql_tool):
    # Analyst cannot select owner_email
    with pytest.raises(AccessDeniedError):
        sql_tool.validate_and_rewrite("SELECT id, owner_email FROM applications", role="analyst")

    # Viewer cannot select owner_email, owner_name, or criticality
    with pytest.raises(AccessDeniedError):
        sql_tool.validate_and_rewrite("SELECT id, owner_email FROM applications", role="viewer")
    with pytest.raises(AccessDeniedError):
        sql_tool.validate_and_rewrite("SELECT id, owner_name FROM applications", role="viewer")
    with pytest.raises(AccessDeniedError):
        sql_tool.validate_and_rewrite("SELECT id, criticality FROM applications", role="viewer")

    # Viewer cannot filter by criticality in WHERE clause
    with pytest.raises(AccessDeniedError):
        sql_tool.validate_and_rewrite("SELECT id, name FROM applications WHERE criticality = 'Tier 1'", role="viewer")



def test_excluding_a_value_the_data_never_records_is_undeterminable():
    from aka.answer import AnswerSynthesizer
    from aka.sql_tool import SQLTool

    template = (
        "SELECT a.id FROM applications a WHERE a.id NOT IN (SELECT at.app_id FROM app_technologies at "
        "JOIN technologies t ON t.id = at.tech_id WHERE t.name LIKE '%{}%')"
    )
    unknown = SQLTool().execute_sql(template.format("OpenTelemetry"), is_direct_sql=True)
    assert unknown["rows"] == [] and unknown["terms_not_in_data"] == ["OpenTelemetry"]
    answer = AnswerSynthesizer().synthesize_answer("Who lacks it?", "sql", {"sql_result": unknown})
    assert "cannot be determined" in answer

    known = SQLTool().execute_sql(template.format("PostgreSQL"), is_direct_sql=True)
    assert known["rows"] and "terms_not_in_data" not in known
