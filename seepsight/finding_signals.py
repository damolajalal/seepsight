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
