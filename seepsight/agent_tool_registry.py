"""Central capability registry and fail-closed tool permission preflight."""
from __future__ import annotations

from copy import deepcopy


TOOL_CATALOG = {
    "scan_procurement_risks": {
        "capability": "findings_investigation", "mode": "read_only",
        "requires_company_workspace": True, "requires_approval": False,
        "description": "Run deterministic procurement risk detectors on authorised company data.",
    },
    "investigate_finding": {
        "capability": "findings_investigation", "mode": "read_only",
        "requires_company_workspace": True, "requires_approval": False,
        "description": "Retrieve and explain source evidence linked to a finding.",
    },
    "calculate_potential_exposure": {
        "capability": "financial_exposure", "mode": "read_only",
        "requires_company_workspace": True, "requires_approval": False,
        "description": "Calculate explicitly recorded potential exposure without calling it confirmed loss.",
    },
    "compare_supplier_quotes": {
        "capability": "price_intelligence", "mode": "read_only",
        "requires_company_workspace": True, "requires_approval": False,
        "description": "Compare compatible recorded supplier quotes.",
    },
    "analyse_supplier_performance": {
        "capability": "supplier_performance", "mode": "read_only",
        "requires_company_workspace": True, "requires_approval": False,
        "description": "Analyse recorded supplier performance evidence.",
    },
    "find_savings_opportunities": {
        "capability": "financial_exposure", "mode": "read_only",
        "requires_company_workspace": True, "requires_approval": False,
        "description": "Identify candidate opportunities; estimates are not realised savings.",
    },
    "forecast_procurement_demand": {
        "capability": "demand_intelligence", "mode": "read_only",
        "requires_company_workspace": True, "requires_approval": False,
        "description": "Forecast from recorded consumption history and explicit assumptions only.",
    },
    "recommend_reorder": {
        "capability": "inventory_intelligence", "mode": "read_only",
        "requires_company_workspace": True, "requires_approval": False,
        "description": "Calculate reorder recommendations from recorded stock and lead-time evidence.",
    },
    "generate_audit_evidence_pack": {
        "capability": "findings_investigation", "mode": "read_only",
        "requires_company_workspace": True, "requires_approval": False,
        "description": "Assemble source-linked evidence without fabricating missing records.",
    },
    "benchmark_procurement_performance": {
        "capability": "internal_peer_benchmarking", "mode": "read_only",
        "requires_company_workspace": True, "requires_approval": False,
        "description": "Compare explicitly recorded internal peer metrics only when entity type, metric, unit and period match; never imply industry benchmarks.",
    },
    "assess_intelligence_readiness": {
        "capability": "intelligence_readiness", "mode": "read_only",
        "requires_company_workspace": True, "requires_approval": False,
        "description": "Score source-data presence, identifier completeness/uniqueness and supporting-field coverage; do not imply audit or control effectiveness.",
    },
    "generate_management_report": {
        "capability": "performance_reporting", "mode": "read_only",
        "requires_company_workspace": True, "requires_approval": False,
        "description": "Generate a report from verified workspace evidence.",
    },
    "monitor_open_actions": {
        "capability": "action_monitoring", "mode": "read_only",
        "requires_company_workspace": True, "requires_approval": False,
        "description": "Monitor recorded action status and due dates.",
    },
    "create_investigation": {
        "capability": "approval_gated_action", "mode": "write",
        "requires_company_workspace": True, "requires_approval": True,
        "description": "Create a Jira investigation after explicit user approval.",
    },
    "create_jira_follow_up": {
        "capability": "approval_gated_action", "mode": "write",
        "requires_company_workspace": True, "requires_approval": True,
        "description": "Create or update Jira follow-up work after explicit user approval.",
    },
    "send_supplier_communication": {
        "capability": "approval_gated_action", "mode": "external",
        "requires_company_workspace": True, "requires_approval": True,
        "description": "Send supplier communications only after explicit user approval.",
    },
    "update_purchase_order": {
        "capability": "approval_gated_action", "mode": "write",
        "requires_company_workspace": True, "requires_approval": True,
        "description": "Modify a purchase order only after explicit user approval.",
    },
    "approve_payment": {
        "capability": "approval_gated_action", "mode": "write",
        "requires_company_workspace": True, "requires_approval": True,
        "description": "Approve a payment only after explicit user approval and a verified company authority matrix.",
        "requires_authority": True,
    },
}


def get_tool_spec(tool_name: str) -> dict | None:
    spec = TOOL_CATALOG.get(str(tool_name or "").strip())
    return deepcopy(spec) if spec else None


def check_tool_permission(tool_name: str, workspace: dict | None,
                          authenticated_company_id: str = "",
                          authenticated_user_id: str = "",
                          approval_granted: bool = False,
                          authority_verified: bool = False) -> dict:
    """Check whether a tool may be invoked; this function never invokes it."""
    spec = get_tool_spec(tool_name)
    if spec is None:
        return {"status": "failed", "execution_permitted": False,
                "reason": "Unknown tool; no invocation is permitted."}
    if not isinstance(workspace, dict):
        return {"status": "not_authorised", "execution_permitted": False,
                "reason": "A verified workspace is required."}
    company_id = str(workspace.get("company_id") or "").strip()
    auth_company = str(authenticated_company_id or "").strip()
    user_id = str(authenticated_user_id or "").strip()
    if (workspace.get("demo_mode") or str(workspace.get("kind") or "").casefold() == "demo"
            or not company_id or not auth_company or company_id != auth_company or not user_id):
        return {"status": "not_authorised", "execution_permitted": False,
                "reason": "The active workspace does not match an authenticated company user."}
    if spec["requires_approval"] and not approval_granted:
        return {"status": "needs_approval", "execution_permitted": False,
                "reason": "Explicit user approval is required before this action."}
    if spec.get("requires_authority") and not authority_verified:
        return {"status": "not_authorised", "execution_permitted": False,
                "reason": "A verified company authority matrix is required for this action."}
    return {"status": "success", "execution_permitted": True,
            "reason": "Permission preflight passed; this check did not execute the tool."}
