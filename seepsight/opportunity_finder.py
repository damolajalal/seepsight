"""Evidence-backed procurement opportunity discovery.

The engine surfaces review candidates from existing findings. It does not label
potential exposure as savings or infer savings without a validated baseline.
"""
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


def _amount(row):
    for key in ("identified_exposure", "potential_exposure", "leakage"):
        try:
            value = float(pd.to_numeric(row.get(key), errors="coerce"))
        except (TypeError, ValueError):
            continue
        if math.isfinite(value) and value > 0:
            return value
    return None


def _opportunity_type(text):
    if any(term in text for term in ("price", "overbill", "overcharge", "contract")):
        return ("Price and contract review",
                "Validate the transaction against the applicable approved PO or contract price.",
                "Compare item, supplier, currency, unit, quantity and contract validity dates.")
    if any(term in text for term in ("duplicate", "repeated", "split")):
        return ("Transaction duplication review",
                "Review linked transactions together for possible duplication or fragmented purchasing.",
                "Verify exact PO and invoice identifiers, receipt evidence and approval trail.")
    if any(term in text for term in ("delivery", "short", "receipt", "quantity", "defect", "quality")):
        return ("Delivery and quality recovery review",
                "Reconcile ordered, received, accepted and rejected quantities with source records.",
                "Confirm PO/receipt IDs, dated receipt evidence and accepted quantities.")
    if any(term in text for term in ("supplier", "vendor", "compliance")):
        return ("Supplier performance review",
                "Review dated supplier performance and compliance evidence before sourcing changes.",
                "Validate supplier_id and the coverage period of the performance records.")
    return ("Procurement control review",
            "Validate the finding against source records and document a corrective opportunity.",
            "Confirm evidence completeness, source identifiers and accountable reviewer.")


def find_procurement_opportunities(workspace, limit=50):
    """Return conservative opportunity candidates from unique, evidenced findings."""
    if not isinstance(limit, int) or limit < 1 or limit > 200:
        raise ValueError("limit must be an integer between 1 and 200.")
    if not isinstance(workspace, dict):
        workspace = {}
    findings = workspace.get("findings")
    evidence = workspace.get("evidence")
    if not isinstance(findings, pd.DataFrame) or findings.empty:
        return {
            "status": "insufficient_evidence",
            "reason": "No populated findings table is available to identify review opportunities.",
            "opportunities": [],
            "metrics": {"candidate_count": 0, "recorded_potential_exposure": None, "estimated_savings": None},
        }
    if "finding_id" not in findings.columns:
        return {
            "status": "insufficient_evidence",
            "reason": "Finding identifiers are unavailable; distinct opportunity candidates cannot be safely deduplicated.",
            "opportunities": [],
            "metrics": {"candidate_count": 0, "recorded_potential_exposure": None, "estimated_savings": None},
        }

    rows = findings.copy()
    rows["_finding_key"] = rows["finding_id"].map(_text)
    rows = rows[rows["_finding_key"].ne("")].drop_duplicates(subset=["_finding_key"], keep="first")
    opportunities = []
    exposure_values = []
    evidence_sets = []
    for _, row in rows.iterrows():
        finding_id = _text(row.get("finding_id"))
        description = " ".join(_text(row.get(field)) for field in ("finding_type", "category", "title")).casefold()
        kind, action, validation = _opportunity_type(description)
        amount = _amount(row)
        if amount is not None:
            exposure_values.append(amount)
        linked_refs = []
        if isinstance(evidence, pd.DataFrame) and "finding_id" in evidence.columns:
            linked = evidence[evidence["finding_id"].map(_text).eq(finding_id)]
            for column in ("po_id", "order_id", "invoice_id", "invoice_number", "receipt_id", "grn_id", "supplier_id"):
                if column in linked.columns:
                    linked_refs.extend(_text(value) for value in linked[column].tolist() if _text(value))
        evidence_sets.append(set(linked_refs))
        severity = _text(row.get("severity")).casefold()
        priority = "high" if severity in {"critical", "high"} else "normal"
        opportunities.append({
            "opportunity_id": finding_id,
            "finding_id": finding_id,
            "type": kind,
            "description": _text(row.get("finding_type")) or _text(row.get("title")) or "Procurement finding",
            "priority": priority,
            "action": action,
            "validation": validation,
            "recorded_potential_exposure": amount,
            "financial_interpretation": (
                "Recorded potential exposure for investigation; not confirmed loss or savings."
                if amount is not None else
                "Financial value is not quantified from this finding; no savings estimate is made."
            ),
            "evidence_references": list(dict.fromkeys(linked_refs))[:30],
            "evidence_status": "linked" if linked_refs else "no_exact_transaction_references",
            "execution_status": "recommendation_only",
            "approval_required_before_external_or_record_change": True,
        })
    opportunities.sort(key=lambda item: (item["priority"] != "high", item["recorded_potential_exposure"] is None,
                                         -(item["recorded_potential_exposure"] or 0), item["finding_id"]))
    # Do not add candidate amounts where the same source transactions may
    # support multiple findings. Aggregate only when every candidate has
    # transaction references and those reference sets are pairwise disjoint.
    aggregate_is_safe = bool(evidence_sets) and all(evidence_sets)
    seen_refs = set()
    if aggregate_is_safe:
        for reference_set in evidence_sets:
            if seen_refs.intersection(reference_set):
                aggregate_is_safe = False
                break
            seen_refs.update(reference_set)
    positive_exposure = sum(exposure_values) if exposure_values and aggregate_is_safe and len(exposure_values) == len(opportunities) else None
    return {
        "status": "success" if opportunities else "insufficient_evidence",
        "reason": (
            f"{len(opportunities)} distinct evidence-review candidate(s) were identified from saved findings."
            if opportunities else "No findings with usable identifiers are available."
        ),
        "opportunities": opportunities[:limit],
        "metrics": {
            "candidate_count": len(opportunities),
            "recorded_potential_exposure": positive_exposure,
            "estimated_savings": None,
            "currency": _text(workspace.get("cur")) or None,
        },
        "limitations": [
            "These are investigation and improvement candidates, not confirmed savings.",
            "Potential exposure is not a confirmed loss and is not added to realised savings.",
            "No savings estimate is produced without a verified baseline and validated comparison.",
            "Only exact finding_id joins are used for supporting transaction references.",
        ],
    }


def format_opportunities(result):
    if result.get("status") != "success":
        return "Procurement opportunities unavailable: " + _text(result.get("reason"))
    metrics = result.get("metrics") or {}
    lines = ["## Procurement opportunities", _text(result.get("reason")),
             f"- Distinct candidates: {metrics.get('candidate_count', 0)}."]
    amount = metrics.get("recorded_potential_exposure")
    if amount is None:
        lines.append("- Recorded potential exposure: not quantified.")
    else:
        currency = _text(metrics.get("currency"))
        lines.append(f"- Recorded potential exposure for investigation: {currency + ' ' if currency else ''}{amount:,.2f}; not confirmed loss.")
    lines.append("- Estimated savings: not calculated; a validated baseline is required.")
    for item in result.get("opportunities", []):
        lines.append(f"- [{item['priority'].upper()}] {item['finding_id']} — {item['type']}: {item['action']}")
        lines.append("  Validation: " + item["validation"])
        lines.append("  Financial interpretation: " + item["financial_interpretation"])
        if item["evidence_references"]:
            lines.append("  Exact evidence: " + ", ".join(item["evidence_references"]))
        else:
            lines.append("  Evidence warning: no exact linked transaction references are available.")
        lines.append("  Status: recommendation only; approval required before external communication or record changes.")
    for limitation in result.get("limitations", []):
        lines.append("- " + limitation)
    return "\n".join(lines)
