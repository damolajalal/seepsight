"""Clear classification for procurement findings and risk signals."""

import pandas as pd


DETECTED_DISCREPANCY = "Detected discrepancy"
SUSPECTED_RISK_PATTERN = "Suspected risk pattern"
DATA_QUALITY_EXCEPTION = "Data-quality exception"
UNCLASSIFIED_SIGNAL = "Unclassified signal"

# These labels describe the strength/type of the signal, not proof of misconduct.
_DISCREPANCY_TYPES = {
    "short delivery",
    "invoice price above po price",
    "late delivery",
    "defective goods",
    "contract price violation",
    "purchase from unapproved supplier",
    "unapproved price amendment",
    "invoice quantity exceeds accepted receipt",
    "purchase commitments exceed approved budget",
    "payments exceed invoice amount",
    "purchase against rejected requisition",
    "rejected or poor-quality receipt",
    "payment without matching invoice",
    "purchase against expired contract",
}
_RISK_PATTERN_TYPES = {
    "statistical unit-price outlier",
    "unusual order quantity",
    "supplier performance decline",
    "duplicate invoice",
    "duplicate purchase order",
    "duplicate payment reference",
    "repeated supplier returns or disputes",
    "supplier quotation comparison",
    "inventory at or below reorder level",
}
_DATA_QUALITY_TYPES = {
    "missing delivery date",
    "missing defect information",
    "invalid delivery date sequence",
    "delivery status inconsistency",
    "overdue order awaiting receipt confirmation",
}


def classify_finding_signal(finding_type):
    """Classify known finding types without upgrading a review signal to proof."""
    if finding_type is None or pd.isna(finding_type):
        return UNCLASSIFIED_SIGNAL
    key = str(finding_type).strip().casefold()
    if key in _DISCREPANCY_TYPES:
        return DETECTED_DISCREPANCY
    if key in _RISK_PATTERN_TYPES:
        return SUSPECTED_RISK_PATTERN
    if key in _DATA_QUALITY_TYPES:
        return DATA_QUALITY_EXCEPTION
    return UNCLASSIFIED_SIGNAL


def add_finding_signal_class(findings):
    """Return a copy with a conservative, explicit signal-class label."""
    if not isinstance(findings, pd.DataFrame):
        return pd.DataFrame()
    result = findings.copy()
    if "finding_type" in result.columns:
        result["signal_class"] = result["finding_type"].map(classify_finding_signal)
    else:
        result["signal_class"] = UNCLASSIFIED_SIGNAL
    return result



def prioritise_findings(findings):
    """Sort findings by severity first, then supported financial/operational impact."""
    if not isinstance(findings, pd.DataFrame):
        return pd.DataFrame()
    result = findings.copy()
    if result.empty or "severity" not in result.columns:
        return result

    severity_rank = {"high": 0, "medium": 1, "low": 2}
    result["_priority_rank"] = (
        result["severity"].astype("string").str.strip().str.casefold()
        .map(severity_rank).fillna(3)
    )

    exposure = pd.Series(float("nan"), index=result.index, dtype="float64")
    if "identified_exposure" in result.columns:
        exposure = pd.to_numeric(result["identified_exposure"], errors="coerce")
    if "leakage" in result.columns:
        legacy = pd.to_numeric(result["leakage"], errors="coerce")
        exposure = exposure.combine_first(legacy)
    result["_priority_exposure"] = exposure.fillna(0).clip(lower=0)

    for column, helper in (
        ("orders_held", "_priority_orders_held"),
        ("affected_orders", "_priority_affected_orders"),
    ):
        if column in result.columns:
            result[helper] = pd.to_numeric(result[column], errors="coerce").fillna(0).clip(lower=0)
        else:
            result[helper] = 0

    result = result.sort_values(
        ["_priority_rank", "_priority_exposure", "_priority_orders_held", "_priority_affected_orders"],
        ascending=[True, False, False, False],
        kind="mergesort",
    )
    return result.drop(columns=[
        "_priority_rank", "_priority_exposure",
        "_priority_orders_held", "_priority_affected_orders",
    ])
