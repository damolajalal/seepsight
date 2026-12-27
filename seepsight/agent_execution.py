"""Fail-closed dispatcher for explicitly registered Seepsight agent handlers.

Handlers are supplied by trusted application code, never selected from model output.
This module does not provide network, filesystem, or dynamic-import execution.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from typing import Any

from seepsight.agent_execution_state import transition_agent_step
from seepsight.agent_tool_registry import check_tool_permission, get_tool_spec


def _record_execution_audit(context, tool_name, status, *, evidence_refs=None,
                            external_reference="", approval_granted=False):
    """Persist a bounded company-scoped agent execution event when authorised."""
    workspace = context.get("workspace") if isinstance(context, dict) else None
    if not isinstance(workspace, dict) or workspace.get("demo_mode") or str(workspace.get("kind", "")).casefold() == "demo":
        return None
    company_id = str(workspace.get("company_id") or "").strip()
    if not company_id:
        return None
    try:
        from seepsight import firestore_db
        event_type = (
            "agent.step_completed"
            if status in {"success", "failed", "insufficient_evidence"}
            else "agent.step_blocked"
        )
        return firestore_db.write_company_audit_event(
            company_id, event_type, "agent_step", None,
            {
                "tool_name": str(tool_name)[:100],
                "status": str(status)[:40],
                "approval_granted": bool(approval_granted),
                "evidence_refs": [str(item)[:160] for item in (evidence_refs or [])[:25]],
                "external_reference": str(external_reference or "")[:160],
            },
        )
    except Exception:
        # Audit availability must not change the result of an already-run handler.
        return None


Handler = Callable[[dict[str, Any]], dict[str, Any]]


def execute_agent_step(
    step: dict[str, Any],
    context: dict[str, Any],
    handlers: Mapping[str, Handler],
    *,
    authenticated_company_id: str = "",
    authenticated_user_id: str = "",
    approval_granted: bool = False,
    approval_request_id: str = "",
    authority_verified: bool = False,
    occurred_at: str = "",
) -> dict[str, Any]:
    """Run one allowlisted handler only after permission and lifecycle checks.

    The caller must supply a trusted, statically constructed handler mapping.
    A handler must return a dictionary containing evidence_refs for analytical
    success, or external_reference for an approved external/write action.
    """
    if not isinstance(step, dict) or not isinstance(context, dict):
        return {"status": "failed", "executed": False,
                "error": "A step and execution context must be dictionaries."}
    tool_name = str(step.get("tool_name") or "").strip()
    spec = get_tool_spec(tool_name)
    if spec is None:
        return {"status": "failed", "executed": False,
                "error": "Unknown tool; no handler was invoked."}
    handler = handlers.get(tool_name) if isinstance(handlers, Mapping) else None
    if not callable(handler):
        return {"status": "failed", "executed": False,
                "error": "No trusted handler is registered for this tool."}
    # Payment execution stays disabled until authority is resolved from a
    # server-verified company approval matrix, not a caller-provided boolean.
    if tool_name == "approve_payment":
        _record_execution_audit(context, tool_name, "not_authorised")
        return {"status": "not_authorised", "executed": False,
                "error": "Payment actions remain blocked until a server-verified authority matrix is integrated."}
    # A caller-supplied boolean is not an approval credential. Write actions
    # require a persisted owner-reviewed request fetched again at execution time.
    approval_request_id = str(approval_request_id or context.get("approval_request_id") or "").strip()
    if spec.get("requires_approval"):
        workspace = context.get("workspace")
        company_id = str(workspace.get("company_id") or "").strip() if isinstance(workspace, dict) else ""
        request_id = approval_request_id
        approval_record = None
        if company_id and request_id:
            try:
                from seepsight import firestore_db
                approval_record = firestore_db.get_company_agent_approval_request(
                    company_id, request_id
                )
            except Exception:
                approval_record = None
        expiry = approval_record.get("expires_at") if isinstance(approval_record, dict) else None
        if expiry and hasattr(expiry, "tzinfo"):
            if expiry.tzinfo is None:
                expiry = expiry.replace(tzinfo=timezone.utc)
            not_expired = expiry > datetime.now(timezone.utc)
        else:
            not_expired = False
        approval_granted = bool(
            isinstance(approval_record, dict)
            and approval_record.get("status") == "approved"
            and approval_record.get("tool_name") == tool_name
            and approval_record.get("reviewer_uid")
            and not_expired
        )
    else:
        approval_granted = False

    permission = check_tool_permission(
        tool_name, context.get("workspace"),
        authenticated_company_id=authenticated_company_id,
        authenticated_user_id=authenticated_user_id,
        approval_granted=approval_granted,
        authority_verified=authority_verified,
    )
    if permission.get("status") != "success" or not permission.get("execution_permitted"):
        status = permission.get("status") or "not_authorised"
        _record_execution_audit(context, tool_name, status, approval_granted=approval_granted)
        return {"status": status, "executed": False,
                "permission": permission, "error": permission.get("reason")}
    if spec.get("requires_approval"):
        try:
            from seepsight import firestore_db
            claim = firestore_db.claim_agent_approval_request(
                str(context["workspace"]["company_id"]), approval_request_id, tool_name
            )
        except Exception:
            claim = {"status": "not_authorised"}
        if claim.get("status") != "executing":
            status = "needs_approval" if claim.get("status") != "not_authorised" else "not_authorised"
            _record_execution_audit(context, tool_name, status, approval_granted=False)
            return {"status": status, "executed": False, "permission": permission,
                    "error": "The approved request could not be claimed for this execution."}
        # Recheck company/user/tool permissions after atomically consuming approval.
        permission = check_tool_permission(
            tool_name, context.get("workspace"),
            authenticated_company_id=authenticated_company_id,
            authenticated_user_id=authenticated_user_id,
            approval_granted=True,
            authority_verified=authority_verified,
        )
        if permission.get("status") != "success" or not permission.get("execution_permitted"):
            try:
                firestore_db.finish_agent_approval_request(
                    str(context["workspace"]["company_id"]), approval_request_id, "failed"
                )
            except Exception:
                pass
            status = permission.get("status") or "not_authorised"
            _record_execution_audit(context, tool_name, status, approval_granted=True)
            return {"status": status, "executed": False, "permission": permission,
                    "error": permission.get("reason")}

    started = transition_agent_step(
        step, "running", permission_status="success",
        approval_granted=approval_granted,
    )
    if not started.get("ok"):
        # A persisted approval has already been atomically consumed above.
        # Do not leave it permanently in "executing" if the supplied step
        # cannot enter its running state.
        if spec.get("requires_approval"):
            try:
                from seepsight import firestore_db
                firestore_db.finish_agent_approval_request(
                    str(context["workspace"]["company_id"]),
                    approval_request_id,
                    "failed",
                )
            except Exception:
                # A failed finalisation must not make the consumed approval
                # replayable; it remains executing and therefore fail-closed.
                pass
        transition_status = started.get("status")
        status = (transition_status if transition_status in {
            "needs_approval", "not_authorised", "insufficient_evidence"
        } else "failed")
        _record_execution_audit(
            context, tool_name, status, approval_granted=approval_granted
        )
        return {"status": status, "executed": False,
                "permission": permission, "transition": started,
                "error": started.get("error")}
    safe_context = dict(context)
    safe_context["tool_name"] = tool_name
    try:
        result = handler(safe_context)
    except Exception as exc:
        failed = transition_agent_step(
            started["step"], "failed", error_message=type(exc).__name__,
            occurred_at=occurred_at,
        )
        if spec.get("requires_approval"):
            try:
                from seepsight import firestore_db
                firestore_db.finish_agent_approval_request(
                    str(context["workspace"]["company_id"]), approval_request_id, "failed"
                )
            except Exception:
                pass
        _record_execution_audit(context, tool_name, "failed", approval_granted=approval_granted)
        return {"status": "failed", "executed": True,
                "permission": permission, "transition": failed,
                "error": "The registered handler failed."}
    if not isinstance(result, dict):
        result = {}
    if result.get("status") not in (None, "success"):
        requested_status = str(result.get("status"))
        if requested_status not in {"insufficient_evidence", "not_authorised", "failed"}:
            requested_status = "failed"
        transition = transition_agent_step(
            started["step"], requested_status,
            error_message=str(result.get("error") or "Handler reported failure"),
            occurred_at=occurred_at,
        )
        if spec.get("requires_approval"):
            try:
                from seepsight import firestore_db
                firestore_db.finish_agent_approval_request(
                    str(context["workspace"]["company_id"]), approval_request_id, "failed",
                    external_reference=result.get("external_reference") or "",
                )
            except Exception:
                pass
        _record_execution_audit(context, tool_name, requested_status,
                                evidence_refs=result.get("evidence_refs") or [],
                                external_reference=result.get("external_reference") or "",
                                approval_granted=approval_granted)
        return {"status": requested_status, "executed": True,
                "permission": permission, "transition": transition,
                "result": result}
    if spec.get("requires_approval"):
        transition = transition_agent_step(
            started["step"], "success", approval_granted=approval_granted,
            permission_status="success",
            external_reference=str(result.get("external_reference") or ""),
            evidence_refs=result.get("evidence_refs") or [],
            occurred_at=occurred_at,
        )
    else:
        transition = transition_agent_step(
            started["step"], "success", permission_status="success",
            evidence_refs=result.get("evidence_refs") or [],
            occurred_at=occurred_at,
        )
    if not transition.get("ok") or transition.get("status") != "success":
        outcome = transition.get("status") or "insufficient_evidence"
        if spec.get("requires_approval"):
            try:
                from seepsight import firestore_db
                firestore_db.finish_agent_approval_request(
                    str(context["workspace"]["company_id"]), approval_request_id, "failed",
                    external_reference=result.get("external_reference") or "",
                )
            except Exception:
                pass
        _record_execution_audit(
            context, tool_name, outcome,
            evidence_refs=result.get("evidence_refs") or [],
            approval_granted=approval_granted,
        )
        return {"status": outcome, "executed": True,
                "permission": permission, "transition": transition,
                "error": transition.get("error"),
                "result": result}
    approval_finalization_status = "not_required"
    if spec.get("requires_approval"):
        try:
            from seepsight import firestore_db
            finalization = firestore_db.finish_agent_approval_request(
                str(context["workspace"]["company_id"]), approval_request_id, "completed",
                external_reference=result.get("external_reference") or "",
            )
            approval_finalization_status = (
                "completed"
                if isinstance(finalization, dict) and finalization.get("status") == "completed"
                else "finalization_pending"
            )
        except Exception:
            # The external action succeeded, but the durable approval record may
            # still be executing. Surface that reconciliation requirement; never
            # make the consumed approval replayable.
            approval_finalization_status = "finalization_pending"
    _record_execution_audit(context, tool_name, "success",
                            evidence_refs=result.get("evidence_refs") or [],
                            external_reference=result.get("external_reference") or "",
                            approval_granted=approval_granted)
    response = {"status": "success", "executed": True,
                "permission": permission, "transition": transition,
                "result": result}
    if spec.get("requires_approval"):
        response["approval_finalization_status"] = approval_finalization_status
        if approval_finalization_status == "finalization_pending":
            response["warning"] = (
                "The approved external action succeeded, but its approval record "
                "could not be finalised. Reconcile the record before treating the "
                "workflow as fully closed."
            )
    return response
