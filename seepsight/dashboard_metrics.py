"""Accurate executive-level metrics for company procurement dashboards."""

import pandas as pd


def _numeric_total(frame, column):
    if not isinstance(frame, pd.DataFrame) or column not in frame.columns:
        return None
    values = pd.to_numeric(frame[column], errors="coerce").dropna()
    if values.empty:
        return 0.0
    return float(values.sum())


def compute_executive_metrics(monthly, findings, evidence):
    """Calculate review volume and unique affected transactions without double-counting."""
    spend = _numeric_total(monthly, "spend")
    transaction_total = _numeric_total(monthly, "orders")
    exposure = _numeric_total(findings, "identified_exposure")
    held_value = _numeric_total(findings, "order_value_held_up")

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

    return {
        "transactions_reviewed": total_count,
        "transactions_with_issues": affected_transactions,
        "issue_groups": issue_count,
        "issue_rate": issue_rate,
        "spend_reviewed": spend,
        "potential_exposure": exposure,
        "orders_awaiting_attention": held_value,
    }
