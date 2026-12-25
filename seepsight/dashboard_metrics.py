"""Accurate executive-level metrics for company procurement dashboards."""

import pandas as pd


def _numeric_total(frame, column):
    if not isinstance(frame, pd.DataFrame) or column not in frame.columns:
        return None
    values = pd.to_numeric(frame[column], errors="coerce").replace([float("inf"), float("-inf")], float("nan")).dropna()
    if values.empty:
        return 0.0
    return float(values.sum())


def _exposure_values(findings):
    """Return one monetary value per finding without double-counting aliases."""
    if not isinstance(findings, pd.DataFrame) or findings.empty:
        return pd.Series(dtype="float64"), None
    values = pd.Series(float("nan"), index=findings.index, dtype="float64")
    field_used = None
    if "identified_exposure" in findings.columns:
        values = pd.to_numeric(findings["identified_exposure"], errors="coerce").replace([float("inf"), float("-inf")], float("nan"))
        field_used = "identified_exposure"
    if "leakage" in findings.columns:
        leakage = pd.to_numeric(findings["leakage"], errors="coerce").replace([float("inf"), float("-inf")], float("nan"))
        if field_used is None:
            values = leakage
            field_used = "leakage"
        else:
            # Legacy and live workspace payloads can expose different aliases.
            # Fill only missing values; never add the same amount twice.
            values = values.combine_first(leakage)
    return values, field_used


def build_exposure_breakdown(findings):
    """Summarise recorded exposure by finding type without inventing valuations.

    Zero or missing amounts are deliberately not converted into estimates here.
    A zero can mean a non-financial control finding or a financially relevant
    finding for which the source data did not support a defensible calculation.
    """
    columns = [
        "finding_type", "finding_groups", "groups_with_positive_exposure",
        "groups_without_positive_exposure", "potential_exposure",
    ]
    if not isinstance(findings, pd.DataFrame) or findings.empty:
        return pd.DataFrame(columns=columns), {
            "groups_with_positive_exposure": 0,
            "groups_without_positive_exposure": 0,
            "groups_without_recorded_amount": 0,
            "exposure_field": None,
        }

    values, field_used = _exposure_values(findings)
    positive = values.gt(0).fillna(False)
    no_positive = ~positive
    types = (
        findings["finding_type"].astype("string").fillna("Unclassified")
        if "finding_type" in findings.columns
        else pd.Series("Unclassified", index=findings.index, dtype="string")
    )
    working = pd.DataFrame({
        "finding_type": types,
        "_positive": positive.astype(int),
        "_no_positive": no_positive.astype(int),
        "_amount": values.where(positive, 0.0),
    })
    breakdown = (
        working.groupby("finding_type", dropna=False)
        .agg(
            finding_groups=("_positive", "size"),
            groups_with_positive_exposure=("_positive", "sum"),
            groups_without_positive_exposure=("_no_positive", "sum"),
            potential_exposure=("_amount", "sum"),
        )
        .reset_index()
    )
    return breakdown[columns], {
        "groups_with_positive_exposure": int(positive.sum()),
        "groups_without_positive_exposure": int(no_positive.sum()),
        "groups_without_recorded_amount": int(values.isna().sum()),
        "exposure_field": field_used,
    }


def compute_executive_metrics(monthly, findings, evidence):
    """Calculate review volume, unique affected transactions and exposure diagnostics."""
    spend = _numeric_total(monthly, "spend")
    transaction_total = _numeric_total(monthly, "orders")
    exposure_values, _ = _exposure_values(findings)
    exposure = float(exposure_values.where(exposure_values > 0, 0).sum())
    held_value = _numeric_total(findings, "order_value_held_up")
    value_for_review = _numeric_total(findings, "value_for_review")

    issue_count = len(findings) if isinstance(findings, pd.DataFrame) else 0

    affected_transactions = None
    if isinstance(evidence, pd.DataFrame) and "po_id" in evidence.columns:
        ids = evidence["po_id"].dropna().astype(str).str.strip()
        ids = ids[ids.ne("")]
        affected_transactions = int(ids.nunique())

    total_count = int(transaction_total) if transaction_total is not None else None
    issue_rate = None
    if total_count and affected_transactions is not None:
        issue_rate = affected_transactions / total_count * 100

    exposure_breakdown, exposure_summary = build_exposure_breakdown(findings)
    return {
        "transactions_reviewed": total_count,
        "transactions_with_issues": affected_transactions,
        "issue_groups": issue_count,
        "issue_rate": issue_rate,
        "spend_reviewed": spend,
        "potential_exposure": exposure,
        "orders_awaiting_attention": held_value,
        "value_for_review": value_for_review,
        "exposure_summary": exposure_summary,
        "exposure_breakdown": exposure_breakdown,
    }
