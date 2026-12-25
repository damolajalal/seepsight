"""Deterministic, evidence-aware explanations for procurement findings.

This module explains saved detector outputs; it does not recalculate findings,
infer causes, or turn review amounts into confirmed losses.
"""
import math

import pandas as pd

from seepsight.finding_signals import classify_finding_signal


_IDENTIFIER_FIELDS = (
    "finding_id", "po_id", "order_id", "invoice_id", "receipt_id",
    "supplier_id", "supplier",
)
_OPERATIONAL_IMPLICATIONS = {
    "Short delivery": "The recorded quantity difference may require a receiving and invoice reconciliation.",
    "Invoice price above PO price": "The recorded price difference may require a check against the approved order and amendments.",
    "Late delivery": "The recorded delivery timing may affect operational schedules or stock availability.",
    "Overdue order awaiting receipt confirmation": "The order needs receipt-status verification before its delivery outcome can be confirmed.",
    "Defective goods": "The recorded quality issue may require inspection and resolution against the accepted quantity.",
    "Slow approvals": "The recorded approval delay may hold up procurement processing.",
}
_NEXT_CHECKS = {
    "Short delivery": "Match the purchase order, goods-received record and invoice quantities.",
    "Invoice price above PO price": "Compare the invoice unit price with the purchase order and any approved price amendment.",
    "Late delivery": "Verify the promised date against the dated goods-received record.",
    "Overdue order awaiting receipt confirmation": "Locate the goods-received note and link it to the purchase order.",
    "Defective goods": "Verify inspection records, affected quantities and the supplier resolution.",
    "Slow approvals": "Review the approval timestamps and the outstanding approval step.",
}


def _text(value):
    if value is None or pd.isna(value):
        return ""
    return str(value).strip()


def _finite_number(value):
    try:
        number = float(pd.to_numeric(value, errors="coerce"))
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _evidence_references(evidence, limit=12):
    if not isinstance(evidence, pd.DataFrame) or evidence.empty:
        return []
    fields = [field for field in _IDENTIFIER_FIELDS if field in evidence.columns]
    if not fields:
        return []
    references = []
    for _, row in evidence[fields].drop_duplicates().head(max(1, int(limit))).iterrows():
        parts = [f"{field}={_text(row[field])}" for field in fields if _text(row[field])]
        if parts:
            references.append("; ".join(parts))
    return references


def explain_finding(finding, evidence, currency=""):
    """Return a structured explanation with explicit evidence and uncertainty."""
    if not isinstance(finding, (dict, pd.Series)):
        finding = {}
    finding = dict(finding)
    evidence = evidence if isinstance(evidence, pd.DataFrame) else pd.DataFrame()
    kind = _text(finding.get("finding_type")) or "Unclassified finding"
    entity = _text(finding.get("entity") or finding.get("supplier"))
    finding_id = _text(finding.get("finding_id"))
    affected = _finite_number(finding.get("affected_orders"))
    exposure = _finite_number(finding.get("identified_exposure"))
    exposure_field = "identified_exposure"
    if exposure is None:
        exposure = _finite_number(finding.get("leakage"))
        exposure_field = "leakage"
    if exposure is not None and exposure <= 0:
        exposure = None

    refs = _evidence_references(evidence)
    if not refs and finding_id:
        refs = [f"finding_id={finding_id}"]
    signal_class = classify_finding_signal(kind)
    label = kind + (f" for {entity}" if entity else "")
    if affected is not None:
        label += f"; {int(affected) if affected.is_integer() else affected:g} affected order(s)"

    if refs:
        evidence_strength = "Traceable evidence"
        evidence_note = f"{len(evidence)} linked evidence row(s) available; references shown below."
    else:
        evidence_strength = "Limited evidence"
        evidence_note = "No traceable transaction identifier is available in the supplied evidence."

    if exposure is None:
        exposure_text = "Not quantified from the supplied finding record. This does not establish zero financial impact."
    else:
        amount = f"{currency} {exposure:,.2f}".strip()
        exposure_text = (
            f"{amount} recorded as potential exposure using {exposure_field}; "
            "this is an amount for investigation, not a confirmed loss."
        )

    unknowns = [
        "The supplied records do not establish intent, misconduct or the root cause.",
        "Any missing source documents or unlinked transactions remain unverified.",
    ]
    if exposure is None:
        unknowns.append("A defensible monetary impact is not available from this finding record.")

    return {
        "finding": label,
        "signal_class": signal_class,
        "what_happened": (
            f"The saved analysis classified this as: {kind}. "
            "This describes the detector output, not proof of intent or misconduct."
        ),
        "evidence_strength": evidence_strength,
        "evidence_note": evidence_note,
        "evidence_references": refs,
        "operational_implication": _OPERATIONAL_IMPLICATIONS.get(
            kind, "Review the underlying records to establish the operational significance."
        ),
        "potential_exposure": exposure_text,
        "unknowns": unknowns,
        "recommended_next_check": _NEXT_CHECKS.get(
            kind, "Review the source records and confirm the finding with the responsible process owner."
        ),
    }


def format_finding_explanation(explanation):
    """Render a structured explanation as concise Markdown."""
    if not isinstance(explanation, dict):
        return "A structured finding explanation is unavailable."
    lines = [
        f"**What happened:** {explanation.get('what_happened', '')}",
        f"**Signal type:** {explanation.get('signal_class', 'Unclassified signal')}",
        f"**Evidence:** {explanation.get('evidence_note', '')}",
    ]
    refs = explanation.get("evidence_references") or []
    if refs:
        lines.append("**Traceable references:** " + "; ".join(refs))
    lines.extend([
        f"**Why it matters:** {explanation.get('operational_implication', '')}",
        f"**Potential exposure:** {explanation.get('potential_exposure', '')}",
        "**What remains unknown:** " + " ".join(explanation.get("unknowns") or []),
        f"**Recommended next check:** {explanation.get('recommended_next_check', '')}",
    ])
    return "\n\n".join(lines)
