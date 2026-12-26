"""Deterministic planning and autonomy guardrails for the Seepsight agent.

The planner proposes read-only analytical steps. It never executes external or
record-changing actions; those require explicit approval in a separate workflow.
"""
from __future__ import annotations

import re
from typing import Any

from seepsight.agent_tool_registry import check_tool_permission, get_tool_spec
from seepsight.agent_execution_state import transition_agent_step


CAPABILITIES = (
    ("financial_exposure", r"\b(exposure|potential loss|financial risk|leakage)\b",
     "Aggregate explicitly recorded potential exposure by finding and currency."),
    ("supplier_performance", r"\b(supplier performance|supplier risk|supplier dependency|supplier concentration|supplier reliability)\b",
     "Review recorded supplier performance and risk evidence."),
    ("price_intelligence", r"\b(price|pricing|quote|commodity|price increase|price trend)\b",
     "Analyse comparable recorded prices, quotes and price movements."),
    ("inventory_intelligence", r"\b(inventory|stockout|stock out|reorder|expiry|expired|excess stock|ageing)\b",
     "Assess recorded inventory, consumption and replenishment evidence."),
    ("demand_intelligence", r"\b(demand|forecast|consumption|usage)\b",
     "Analyse recorded demand and consumption history."),
    ("policy_and_controls", r"\b(policy|approval|contract|compliance|control|authori[sz]ation)\b",
     "Check explicit policy, approval and contract evidence."),
    ("findings_investigation", r"\b(finding|investigat|evidence|discrepan|anomal|duplicate|overbill)\b",
     "Investigate matching findings and their linked source evidence."),
    ("internal_peer_benchmarking", r"\b(benchmark|peer comparison|internal peer)\b",
     "Compare like-for-like recorded internal metrics; do not present them as industry benchmarks."),
    ("intelligence_readiness", r"\b(intelligence readiness|data readiness score|procurement data readiness|readiness for procurement intelligence)\b",
     "Assess source-data readiness, identifier completeness and duplicate-key risk."),
    ("performance_reporting", r"\b(report|performance|kpi|maturity)\b",
     "Summarise recorded procurement performance and evidence coverage."),
    ("action_monitoring", r"\b(action tracker|overdue|open action|action status|alerts?)\b",
     "Review recorded action statuses, due dates and review alerts."),
    ("savings_opportunity", r"\b(savings opportunity|savings pipeline|find savings|savings tracker)\b",
     "Review explicitly recorded savings opportunities and distinguish estimates from realised values."),
    ("audit_evidence", r"\b(audit evidence|evidence pack|audit pack)\b",
     "Assemble source-linked audit evidence and identify missing records."),
)

APPROVAL_PATTERNS = (
    r"\b(create|open|raise|file)\b.{0,35}\b(jira|ticket|issue|investigation)\b",
    r"\b(assign|reassign)\b.{0,30}\b(task|ticket|action|owner)\b",
    r"\b(send|email|contact|notify)\b",
    r"\b(approve|reject|submit|place|issue)\b.{0,35}\b(po|purchase order|payment|supplier)\b",
    r"\b(change|update|edit|delete|modify)\b.{0,35}\b(record|contract|budget|supplier|purchase order|payment)\b",
)


def build_investigation_plan(question: str, page_title: str = "",
                             workspace: dict[str, Any] | None = None) -> dict:
    """Build a bounded, explainable plan without performing any actions."""
    text = str(question or "").strip()
    lowered = text.casefold()
    requested_action = any(re.search(pattern, lowered) for pattern in APPROVAL_PATTERNS)
    tool_for_capability = {
        "financial_exposure": "calculate_potential_exposure",
        "supplier_performance": "analyse_supplier_performance",
        "price_intelligence": "compare_supplier_quotes",
        "inventory_intelligence": "recommend_reorder",
        "demand_intelligence": "forecast_procurement_demand",
        "policy_and_controls": "scan_procurement_risks",
        "findings_investigation": "investigate_finding",
        "internal_peer_benchmarking": "benchmark_procurement_performance",
        "intelligence_readiness": "assess_intelligence_readiness",
        "performance_reporting": "generate_management_report",
        "action_monitoring": "monitor_open_actions",
        "savings_opportunity": "find_savings_opportunities",
        "audit_evidence": "generate_audit_evidence_pack",
        "general_procurement_analysis": "scan_procurement_risks",
    }
    capabilities = [
        {"capability": name, "tool_name": tool_for_capability[name],
         "objective": objective, "execution": "deterministic_read_only",
         "status": "planned"}
        for name, pattern, objective in CAPABILITIES
        if re.search(pattern, lowered)
    ]
    if not capabilities:
        page_capability = {
            "Findings": "findings_investigation",
            "Suppliers": "supplier_performance",
            "Supplier Scorecard": "supplier_performance",
            "Check Before You Pay": "findings_investigation",
            "Best Price Check": "price_intelligence",
            "Price Trends": "price_intelligence",
            "Reorder Planner": "inventory_intelligence",
            "Goals & Performance": "performance_reporting",
        }.get(str(page_title or "").strip())
        page_objectives = {name: objective for name, _, objective in CAPABILITIES}
        if page_capability:
            capabilities = [{
                "capability": page_capability,
                "tool_name": tool_for_capability[page_capability],
                "objective": page_objectives[page_capability],
                "execution": "deterministic_read_only",
                "status": "planned",
            }]
        else:
            capabilities = [{
                "capability": "general_procurement_analysis",
                "tool_name": tool_for_capability["general_procurement_analysis"],
                "objective": "Answer from verified company workspace data and linked evidence.",
                "execution": "deterministic_read_only",
                "status": "planned",
            }]
    # Keep the plan bounded even for broad questions containing many keywords.
    capabilities = capabilities[:5]
    company_id = str((workspace or {}).get("company_id") or "").strip()
    is_demo = bool((workspace or {}).get("demo_mode")) or str((workspace or {}).get("kind") or "").casefold() == "demo"
    if is_demo:
        access = "demo_read_only"
    elif company_id:
        access = "company_workspace_candidate"
    else:
        access = "unverified_workspace"
    steps = []
    for index, capability in enumerate(capabilities, start=1):
        steps.append({
            "step": index,
            **capability,
            "source_scope": "current_workspace_only",
        })
    if requested_action:
        action_tool = (
            "create_jira_follow_up" if "jira" in lowered or "ticket" in lowered
            else "send_supplier_communication" if any(word in lowered for word in ("email", "supplier", "contact", "notify"))
            else "approve_payment" if "payment" in lowered
            else "update_purchase_order" if any(word in lowered for word in ("purchase order", " po "))
            else "create_investigation"
        )
        steps.append({
            "step": len(steps) + 1,
            "capability": "approval_gated_action",
            "tool_name": action_tool,
            "objective": "Prepare the requested external or record-changing action for explicit review.",
            "execution": "approval_required",
            "status": "needs_approval",
            "source_scope": "authorised_integration_only",
        })
    return {
        "objective": text[:1000],
        "page_context": str(page_title or "")[:120],
        "workspace_access": access,
        "steps": steps,
        "requires_approval": requested_action,
        "execution_policy": "No external or record-changing action is executed by the planner.",
    }


def format_plan_for_context(plan: dict) -> str:
    """Compact plan summary suitable for grounding the reasoning model."""
    steps = plan.get("steps") if isinstance(plan, dict) else []
    lines = [
        "Agent investigation plan (planning only; verified calculations remain authoritative):",
        f"- Objective: {plan.get('objective', '')}",
        f"- Current page: {plan.get('page_context') or 'not supplied'}",
        f"- Workspace access classification: {plan.get('workspace_access', 'unverified_workspace')}",
    ]
    for step in steps or []:
        spec = get_tool_spec(step.get("tool_name"))
        description = spec.get("description") if spec else "No registered tool description."
        lines.append(
            f"- Step {step.get('step')}: {step.get('objective')} "
            f"[tool={step.get('tool_name')}; {step.get('execution')}; {step.get('status')}] "
            f"Tool policy: {description}"
        )
    if plan.get("requires_approval"):
        lines.append("- Approval boundary: requested external/record-changing work is not executed; explicit approval is required.")
    return "\n".join(lines)


def validate_investigation_plan(plan: dict) -> dict:
    """Validate tool registration, bounded steps and autonomy boundaries before use."""
    errors = []
    if not isinstance(plan, dict):
        return {"valid": False, "errors": ["Plan must be a dictionary."], "step_count": 0}
    steps = plan.get("steps")
    if not isinstance(steps, list) or not steps:
        return {"valid": False, "errors": ["Plan must contain at least one step."], "step_count": 0}
    if len(steps) > 6:
        errors.append("Plan exceeds the maximum of five read-only steps plus one approval-gated action.")
    action_steps = 0
    for expected_number, step in enumerate(steps, start=1):
        if not isinstance(step, dict):
            errors.append(f"Step {expected_number} is not a valid object.")
            continue
        if step.get("step") != expected_number:
            errors.append(f"Step numbering is not sequential at step {expected_number}.")
        spec = get_tool_spec(step.get("tool_name"))
        if spec is None:
            errors.append(f"Step {expected_number} references an unregistered tool.")
            continue
        if spec.get("requires_approval"):
            action_steps += 1
            if step.get("execution") != "approval_required" or step.get("status") != "needs_approval":
                errors.append(f"Step {expected_number} bypasses its approval gate.")
        elif step.get("execution") != "deterministic_read_only":
            errors.append(f"Step {expected_number} attempts non-read-only execution through an analytical tool.")
        if not str(step.get("objective") or "").strip():
            errors.append(f"Step {expected_number} has no objective.")
    if action_steps > 1:
        errors.append("A plan may contain at most one approval-gated action request.")
    if bool(plan.get("requires_approval")) != bool(action_steps):
        errors.append("Plan approval flag does not match its action steps.")
    return {"valid": not errors, "errors": errors, "step_count": len(steps)}


def preflight_agent_step(step: dict, workspace: dict,
                         authenticated_company_id: str = "",
                         authenticated_user_id: str = "",
                         approval_granted: bool = False,
                         authority_verified: bool = False) -> dict:
    """Apply registry permissions and lifecycle guards without invoking a tool."""
    permission = check_tool_permission(
        step.get("tool_name"), workspace,
        authenticated_company_id=authenticated_company_id,
        authenticated_user_id=authenticated_user_id,
        approval_granted=approval_granted,
        authority_verified=authority_verified,
    )
    if permission.get("status") == "needs_approval":
        transition = transition_agent_step(
            step, "running", permission_status="needs_approval",
            approval_granted=approval_granted,
        )
    elif permission.get("status") != "success":
        transition = transition_agent_step(
            step, "running", permission_status=permission.get("status"),
            approval_granted=approval_granted,
        )
    else:
        transition = transition_agent_step(
            step, "running", permission_status="success",
            approval_granted=approval_granted,
        )
    return {
        "permission": permission,
        "transition": transition,
        "tool_invoked": False,
    }
