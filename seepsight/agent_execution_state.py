"""Safe lifecycle transitions for planned Seepsight agent tool steps."""
from __future__ import annotations

from copy import deepcopy


TERMINAL = {"success", "insufficient_evidence", "not_authorised", "failed", "skipped"}
TRANSITIONS = {
    "planned": {"running", "needs_approval", "insufficient_evidence", "not_authorised", "skipped"},
    "needs_approval": {"running", "skipped", "not_authorised"},
    "running": {"success", "insufficient_evidence", "not_authorised", "failed"},
    "success": set(),
    "insufficient_evidence": set(),
    "not_authorised": set(),
    "failed": set(),
    "skipped": set(),
}


def transition_agent_step(step: dict, target_status: str, *,
                          permission_status: str = "success",
                          approval_granted: bool = False,
                          evidence_refs=None, external_reference: str = "",
                          error_message: str = "", occurred_at: str = "") -> dict:
    """Return a new step plus an audit event; never execute a tool."""
    current = str(step.get("status") or "planned")
    target = str(target_status or "").strip()
    if current not in TRANSITIONS or target not in TRANSITIONS[current]:
        return {"ok": False, "status": current,
                "error": f"Invalid agent step transition: {current} -> {target}.",
                "step": deepcopy(step), "event": None}
    requires_approval = step.get("execution") == "approval_required"
    if target == "running":
        if permission_status == "needs_approval" or (requires_approval and not approval_granted):
            return {"ok": False, "status": "needs_approval",
                    "error": "Explicit approval is required before this action can run.",
                    "step": deepcopy(step), "event": None}
        if permission_status != "success":
            return {"ok": False, "status": "not_authorised",
                    "error": "Tool permission preflight did not pass.",
                    "step": deepcopy(step), "event": None}
    refs = [str(ref).strip() for ref in (evidence_refs or []) if str(ref).strip()]
    external_ref = str(external_reference or "").strip()
    if target == "success":
        if requires_approval and (not approval_granted or not external_ref):
            return {"ok": False, "status": current,
                    "error": "A successful external action requires approval and a recorded external reference.",
                    "step": deepcopy(step), "event": None}
        if not requires_approval and not refs:
            return {"ok": False, "status": "insufficient_evidence",
                    "error": "A read-only step cannot be marked successful without source evidence references.",
                    "step": deepcopy(step), "event": None}
    if target == "failed" and not str(error_message or "").strip():
        return {"ok": False, "status": current,
                "error": "A failed step must include a recorded error reason.",
                "step": deepcopy(step), "event": None}
    updated = deepcopy(step)
    updated["status"] = target
    if refs:
        updated["evidence_refs"] = refs
    if external_ref:
        updated["external_reference"] = external_ref
    if target == "failed":
        updated["error"] = str(error_message).strip()[:500]
    event = {
        "step": step.get("step"),
        "tool_name": step.get("tool_name"),
        "from_status": current,
        "to_status": target,
        "evidence_refs": refs,
        "external_reference": external_ref or None,
        "occurred_at": str(occurred_at or "").strip() or None,
    }
    return {"ok": True, "status": target, "step": updated, "event": event, "error": None}
