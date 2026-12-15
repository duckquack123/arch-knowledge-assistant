"""Tests for GovernanceLayer RBAC, intent refusal, data masking, and audit log access."""
import pytest
from aka.governance import GovernanceLayer, ROLE_PERMISSIONS


@pytest.fixture
def gov():
    return GovernanceLayer()


def test_role_definitions():
    assert "architect" in ROLE_PERMISSIONS
    assert "analyst" in ROLE_PERMISSIONS
    assert "viewer" in ROLE_PERMISSIONS

    assert ROLE_PERMISSIONS["architect"]["can_view_owner_email"] is True
    assert ROLE_PERMISSIONS["analyst"]["can_view_owner_email"] is False
    assert ROLE_PERMISSIONS["analyst"]["can_view_owner_name"] is True
    assert ROLE_PERMISSIONS["viewer"]["can_view_owner_name"] is False
    assert ROLE_PERMISSIONS["viewer"]["can_view_criticality"] is False


def test_check_access_intent_refusal(gov):
    # Viewer asking for email gets refusal
    res_email = gov.check_access_intent("What is the owner email for APP-001?", role="viewer")
    assert res_email is not None
    assert res_email["refusal_flag"] is True
    assert "restricted" in res_email["message"]

    # Viewer asking for criticality gets refusal
    res_crit = gov.check_access_intent("What is the Tier 1 criticality ranking?", role="viewer")
    assert res_crit is not None
    assert res_crit["refusal_flag"] is True

    # Analyst asking for owner name is permitted
    res_name = gov.check_access_intent("Who is the owner name of APP-001?", role="analyst")
    assert res_name is None

    # Architect asking for anything is permitted
    res_arch = gov.check_access_intent("Show me all owner emails and tier ratings", role="architect")
    assert res_arch is None


def test_sanitize_evidence_masking(gov):
    raw_evidence = {
        "id": "APP-001",
        "name": "Core Payment Gateway",
        "owner_name": "Sarah Chen",
        "owner_email": "sarah.chen@bank.internal",
        "criticality": "Tier 1",
    }

    # Architect: nothing redacted
    arch_ev = gov.sanitize_evidence(raw_evidence, role="architect")
    assert arch_ev["owner_email"] == "sarah.chen@bank.internal"
    assert arch_ev["owner_name"] == "Sarah Chen"
    assert arch_ev["criticality"] == "Tier 1"

    # Analyst: only email redacted
    analyst_ev = gov.sanitize_evidence(raw_evidence, role="analyst")
    assert analyst_ev["owner_email"] == "[REDACTED]"
    assert analyst_ev["owner_name"] == "Sarah Chen"
    assert analyst_ev["criticality"] == "Tier 1"

    # Viewer: email, name, and criticality redacted
    viewer_ev = gov.sanitize_evidence(raw_evidence, role="viewer")
    assert viewer_ev["owner_email"] == "[REDACTED]"
    assert viewer_ev["owner_name"] == "[REDACTED]"
    assert viewer_ev["criticality"] == "[REDACTED]"


def test_audit_log_role_boundary(gov):
    # Architect can view audit logs
    logs = gov.get_audit_logs(role="architect", limit=5)
    assert isinstance(logs, list)

    # Analyst is denied
    with pytest.raises(PermissionError):
        gov.get_audit_logs(role="analyst")

    # Viewer is denied
    with pytest.raises(PermissionError):
        gov.get_audit_logs(role="viewer")

