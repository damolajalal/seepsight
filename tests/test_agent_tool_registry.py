from seepsight.agent_tool_registry import (
    TOOL_CATALOG, check_tool_permission, get_tool_spec,
)


def company_workspace():
    return {"company_id": "COMPANY-1", "demo_mode": False}


def test_read_only_tool_passes_matching_company_preflight_without_execution():
    result = check_tool_permission(
        "investigate_finding", company_workspace(), "COMPANY-1", "USER-1")
    assert result["status"] == "success"
    assert result["execution_permitted"] is True
    assert "did not execute" in result["reason"]


def test_write_tool_requires_explicit_approval():
    pending = check_tool_permission(
        "create_jira_follow_up", company_workspace(), "COMPANY-1", "USER-1")
    approved = check_tool_permission(
        "create_jira_follow_up", company_workspace(), "COMPANY-1", "USER-1",
        approval_granted=True)
    assert pending["status"] == "needs_approval"
    assert pending["execution_permitted"] is False
    assert approved["status"] == "success"


def test_demo_workspace_is_not_authorised_for_company_tools():
    result = check_tool_permission(
        "calculate_potential_exposure",
        {"company_id": "COMPANY-1", "demo_mode": True},
        "COMPANY-1", "USER-1")
    assert result["status"] == "not_authorised"


def test_cross_company_or_missing_user_fails_closed():
    mismatch = check_tool_permission(
        "generate_management_report", company_workspace(), "COMPANY-2", "USER-1")
    missing_user = check_tool_permission(
        "generate_management_report", company_workspace(), "COMPANY-1", "")
    assert mismatch["status"] == "not_authorised"
    assert missing_user["status"] == "not_authorised"


def test_unknown_tool_never_passes_preflight():
    result = check_tool_permission("invented_tool", company_workspace(), "COMPANY-1", "USER-1")
    assert result["status"] == "failed"
    assert not result["execution_permitted"]


def test_catalog_distinguishes_read_only_and_approval_gated_tools():
    assert all(not spec["requires_approval"] for name, spec in TOOL_CATALOG.items() if spec["mode"] == "read_only")
    assert all(spec["requires_approval"] for name, spec in TOOL_CATALOG.items() if spec["mode"] in {"write", "external"})
    assert get_tool_spec("approve_payment")["mode"] == "write"


def test_payment_approval_requires_explicit_approval_and_authority_matrix():
    pending = check_tool_permission(
        "approve_payment", company_workspace(), "COMPANY-1", "USER-1",
        approval_granted=True)
    authorised = check_tool_permission(
        "approve_payment", company_workspace(), "COMPANY-1", "USER-1",
        approval_granted=True, authority_verified=True)
    assert pending["status"] == "not_authorised"
    assert "authority matrix" in pending["reason"]
    assert authorised["status"] == "success"
