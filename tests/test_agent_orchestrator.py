from seepsight.agent_orchestrator import (build_investigation_plan, format_plan_for_context, validate_investigation_plan)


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


def test_generated_plan_passes_pre_execution_validation():
    plan = build_investigation_plan("Investigate price trends and exposure", "Analysis",
                                    {"company_id": "C1"})
    result = validate_investigation_plan(plan)
    assert result["valid"] is True
    assert result["errors"] == []


def test_plan_validation_rejects_unregistered_tool():
    plan = build_investigation_plan("Review findings", "Findings", {"company_id": "C1"})
    plan["steps"][0]["tool_name"] = "unregistered_action"
    result = validate_investigation_plan(plan)
    assert result["valid"] is False
    assert any("unregistered tool" in error for error in result["errors"])


def test_plan_validation_rejects_write_tool_without_approval_gate():
    plan = build_investigation_plan("Create a Jira investigation", "Findings",
                                    {"company_id": "C1"})
    action = plan["steps"][-1]
    action["execution"] = "deterministic_read_only"
    action["status"] = "planned"
    result = validate_investigation_plan(plan)
    assert result["valid"] is False
    assert any("bypasses its approval gate" in error for error in result["errors"])


def test_page_context_selects_relevant_capability_for_underspecified_question():
    findings = build_investigation_plan("What needs attention?", "Findings",
                                        {"company_id": "C1"})
    prices = build_investigation_plan("What needs attention?", "Price Trends",
                                      {"company_id": "C1"})
    assert findings["steps"][0]["capability"] == "findings_investigation"
    assert prices["steps"][0]["capability"] == "price_intelligence"


def test_savings_and_audit_requests_route_to_their_registered_tools():
    savings = build_investigation_plan("Review the savings opportunity pipeline", "Overview",
                                       {"company_id": "C1"})
    audit = build_investigation_plan("Prepare an audit evidence pack", "Findings",
                                     {"company_id": "C1"})
    assert savings["steps"][0]["tool_name"] == "find_savings_opportunities"
    assert audit["steps"][0]["tool_name"] == "generate_audit_evidence_pack"
    assert validate_investigation_plan(savings)["valid"]
    assert validate_investigation_plan(audit)["valid"]


def test_preflight_starts_read_only_tool_only_for_matching_company_user():
    from seepsight.agent_orchestrator import preflight_agent_step

    plan = build_investigation_plan("Investigate findings", "Findings",
                                    {"company_id": "C1"})
    result = preflight_agent_step(plan["steps"][0], {"company_id": "C1"},
                                  "C1", "U1")
    assert result["permission"]["status"] == "success"
    assert result["transition"]["status"] == "running"
    assert result["tool_invoked"] is False


def test_preflight_holds_jira_action_until_explicit_approval():
    from seepsight.agent_orchestrator import preflight_agent_step

    plan = build_investigation_plan("Create a Jira investigation", "Findings",
                                    {"company_id": "C1"})
    action = plan["steps"][-1]
    pending = preflight_agent_step(action, {"company_id": "C1"}, "C1", "U1")
    approved = preflight_agent_step(action, {"company_id": "C1"}, "C1", "U1",
                                    approval_granted=True)
    assert pending["permission"]["status"] == "needs_approval"
    assert pending["transition"]["status"] == "needs_approval"
    assert approved["transition"]["status"] == "running"
    assert approved["tool_invoked"] is False


def test_preflight_blocks_cross_company_and_payment_without_authority():
    from seepsight.agent_orchestrator import preflight_agent_step

    plan = build_investigation_plan("Create a Jira investigation", "Findings",
                                    {"company_id": "C1"})
    action = plan["steps"][-1]
    cross_company = preflight_agent_step(action, {"company_id": "C1"}, "C2", "U1",
                                         approval_granted=True)
    payment_plan = build_investigation_plan("Approve this payment", "Overview",
                                            {"company_id": "C1"})
    payment = preflight_agent_step(payment_plan["steps"][-1], {"company_id": "C1"},
                                   "C1", "U1", approval_granted=True)
    assert cross_company["permission"]["status"] == "not_authorised"
    assert payment["permission"]["status"] == "not_authorised"
    assert payment["tool_invoked"] is False


def test_readiness_request_routes_to_dedicated_readiness_tool():
    plan = build_investigation_plan(
        "Show procurement intelligence readiness and data readiness score",
        "Overview", {"company_id": "C1"})
    assert len(plan["steps"]) == 1
    assert plan["steps"][0]["capability"] == "intelligence_readiness"
    assert plan["steps"][0]["tool_name"] == "assess_intelligence_readiness"
    assert validate_investigation_plan(plan)["valid"]


def test_internal_benchmark_request_routes_to_comparable_peer_engine():
    plan = build_investigation_plan(
        "Run a peer benchmark for on-time delivery",
        "Suppliers", {"company_id": "C1"})
    assert plan["steps"][0]["capability"] == "internal_peer_benchmarking"
    assert plan["steps"][0]["tool_name"] == "benchmark_procurement_performance"
    assert len(plan["steps"]) == 1
    assert validate_investigation_plan(plan)["valid"]



def test_b48_to_b53_requests_route_to_registered_procurement_capabilities():
    cases = [
        ("Show management action tracker", "action_monitoring", "monitor_open_actions"),
        ("Show investigation history", "findings_investigation", "investigate_finding"),
        ("Generate procurement performance report", "performance_reporting", "generate_management_report"),
        ("Review savings opportunity pipeline", "savings_opportunity", "find_savings_opportunities"),
        ("Show procurement alerts", "action_monitoring", "monitor_open_actions"),
        ("Aggregate potential exposure by currency", "financial_exposure", "calculate_potential_exposure"),
    ]
    for question, capability, tool_name in cases:
        plan = build_investigation_plan(question, "Overview", {"company_id": "C1"})
        matching = [step for step in plan["steps"] if step["capability"] == capability]
        assert matching, question
        assert matching[0]["tool_name"] == tool_name
        assert validate_investigation_plan(plan)["valid"], question
