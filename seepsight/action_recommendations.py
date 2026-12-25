"""Evidence-grounded, approval-aware procurement action recommendations."""
import math
import pandas as pd


def _text(value):
    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        return ""
    return str(value).strip()


def _exposure(row):
    for key in ("identified_exposure", "potential_exposure", "leakage"):
        try:
            value = float(pd.to_numeric(row.get(key), errors="coerce"))
        except (TypeError, ValueError):
            continue
        if math.isfinite(value) and value > 0:
            return value
    return None


def recommend_actions(workspace, finding_id):
    findings = workspace.get("findings")
    if not isinstance(findings, pd.DataFrame) or "finding_id" not in findings.columns:
        return {"status": "insufficient_evidence", "reason": "Finding records or finding_id are unavailable.", "recommendations": []}
    selected = findings[findings["finding_id"].map(_text) == _text(finding_id)]
    if len(selected) != 1:
        return {"status": "insufficient_evidence", "reason": "Finding ID does not identify exactly one finding.", "recommendations": []}
    row = selected.iloc[0]
    kind = " ".join(_text(row.get(k)) for k in ("finding_type", "category", "title")).casefold()
    if any(k in kind for k in ("duplicate", "repeated", "split")):
        action = "Review the linked transactions together and verify whether they represent duplicate or fragmented purchasing."
        checks = ["Compare exact PO, invoice and supplier identifiers.", "Confirm the recorded goods or services receipt."]
        confidence = "medium"
    elif any(k in kind for k in ("price", "overbill", "overcharge", "cost")):
        action = "Compare the transaction price with the applicable contract or approved PO price before payment or adjustment."
        checks = ["Verify currency, unit of measure, quantity and contract dates.", "Confirm the same item and supplier are being compared."]
        confidence = "medium"
    elif any(k in kind for k in ("delivery", "receipt", "quantity", "quality", "defect")):
        action = "Reconcile the PO against receipt and quality evidence; request a documented operational review where records disagree."
        checks = ["Verify exact PO and receipt identifiers and recorded dates.", "Confirm accepted, rejected and outstanding quantities."]
        confidence = "medium"
    elif any(k in kind for k in ("supplier", "vendor")):
        action = "Review linked supplier performance and compliance evidence before changing sourcing or supplier status."
        checks = ["Validate identity using supplier_id.", "Review dated performance and compliance records."]
        confidence = "low"
    else:
        action = "Validate the finding against its source records and document the outcome before changing any procurement or financial record."
        checks = ["Confirm source identifiers and evidence completeness.", "Record whether the discrepancy is confirmed, explained or unresolved."]
        confidence = "low"
    amount = _exposure(row)
    impact = (f"Recorded potential exposure for investigation: {amount:,.2f}. This is not a confirmed loss."
              if amount is not None else "Financial impact is not quantified from the available finding fields.")
    evidence = workspace.get("evidence")
    refs = []
    if isinstance(evidence, pd.DataFrame) and "finding_id" in evidence.columns:
        linked = evidence[evidence["finding_id"].map(_text) == _text(finding_id)]
        for col in ("po_id", "order_id", "invoice_id", "invoice_number", "receipt_id", "grn_id", "supplier_id"):
            if col in linked.columns:
                refs.extend(_text(v) for v in linked[col].tolist() if _text(v))
    severity = _text(row.get("severity")).casefold()
    recommendation = {
        "finding_id": _text(finding_id),
        "action": action,
        "checks": checks,
        "priority": "high" if severity in ("critical", "high") else "normal",
        "confidence": confidence if refs else "low",
        "impact": impact,
        "prerequisites": ["Open cited source records and verify identifiers.", "Assign an accountable reviewer and record the decision."],
        "evidence_references": list(dict.fromkeys(refs))[:30],
        "approval_required": True,
        "approval_reason": "Jira creation/assignment, supplier communication and changes to POs, payments, supplier status or financial records require explicit approval.",
        "execution_status": "recommendation_only",
    }
    if not refs:
        recommendation["evidence_warning"] = "No exact linked transaction identifiers are available; validate before acting."
    return {"status": "success", "finding_id": _text(finding_id), "recommendations": [recommendation]}


def format_recommendations(result):
    if result.get("status") != "success":
        return "Action recommendations unavailable: " + _text(result.get("reason"))
    lines = ["**Recommended next action**"]
    for item in result.get("recommendations", []):
        lines.extend([
            "- " + item["action"],
            "- Priority: " + item["priority"] + "; confidence: " + item["confidence"] + ".",
            "- Expected impact: " + item["impact"],
            "- Prerequisites: " + "; ".join(item["prerequisites"]),
            "- Verification: " + "; ".join(item["checks"]),
            "- Approval required: " + item["approval_reason"],
            "- Execution status: recommendation only; no action has been taken.",
        ])
        if item["evidence_references"]:
            lines.append("- Exact evidence references: " + ", ".join(item["evidence_references"]))
        if item.get("evidence_warning"):
            lines.append("- " + item["evidence_warning"])
    return "\n".join(lines)
