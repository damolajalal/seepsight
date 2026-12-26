from seepsight.agent_orchestrator import build_investigation_plan, format_plan_for_context


def test_plans_multiple_read_only_capabilities_in_bounded_order():
    plan = build_investigation_plan(
        "Investigate supplier price trends and exposure",
        "Analysis", {"company_id": "C1"})
    names = [step["capability"] for step in plan["steps"]]
    assert "price_intelligence" in names
    assert "financial_exposure" in names
    assert len(plan["steps"]) <= 5
    assert not plan["requires_approval"]


def test_external_jira_action_is_planned_but_never_executed():
    plan = build_investigation_plan(
        "Create a Jira investigation and assign it to the procurement lead",
        "Findings", {"company_id": "C1"})
    approval = [step for step in plan["steps"] if step["capability"] == "approval_gated_action"]
    assert plan["requires_approval"] is True
    assert approval and approval[0]["status"] == "needs_approval"
    assert approval[0]["execution"] == "approval_required"


def test_demo_and_unverified_workspaces_are_classified():
    demo = build_investigation_plan("Review findings", "Findings", {"demo_mode": True})
    unknown = build_investigation_plan("Review findings", "Findings", {})
    assert demo["workspace_access"] == "demo_read_only"
    assert unknown["workspace_access"] == "unverified_workspace"


def test_empty_question_gets_general_grounded_plan():
    plan = build_investigation_plan("", "Overview", {"company_id": "C1"})
    assert plan["steps"][0]["capability"] == "general_procurement_analysis"


def test_plan_context_explains_approval_boundary():
    plan = build_investigation_plan("Send an email to supplier", "Suppliers", {"company_id": "C1"})
    context = format_plan_for_context(plan)
    assert "planning only" in context
    assert "explicit approval is required" in context


def test_each_planned_capability_maps_to_a_registered_tool():
    from seepsight.agent_tool_registry import get_tool_spec

    plan = build_investigation_plan("Investigate price trends and inventory reorder risk", "Analysis",
                                    {"company_id": "C1"})
    for step in plan["steps"]:
        assert get_tool_spec(step["tool_name"]) is not None


def test_jira_action_uses_approval_gated_registered_tool():
    from seepsight.agent_tool_registry import get_tool_spec

    plan = build_investigation_plan("Create a Jira investigation", "Findings",
                                    {"company_id": "C1"})
    action = plan["steps"][-1]
    assert action["tool_name"] == "create_jira_follow_up"
    assert get_tool_spec(action["tool_name"])["requires_approval"] is True
