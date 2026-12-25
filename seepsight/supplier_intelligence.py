"""Transparent supplier performance summaries from validated monthly metrics.

This module deliberately avoids a composite supplier score. Missing observations
remain missing, and latest-month rates are not misrepresented as full-period rates.
"""
from __future__ import annotations

import pandas as pd


_REQUIRED_COLUMNS = {"supplier", "po_month"}
_SUM_FIELDS = (
    "orders", "spend", "late_orders", "delivery_observed_orders", "short_units",
    "orders_with_shortage", "eligible_receipt_orders",
    "price_variance_orders", "slow_approval_orders", "short_delivery_exposure",
    "price_variance_exposure", "potential_exposure",
)
_LATEST_FIELDS = (
    "avg_days_late", "late_rate", "fill_rate", "shortfall_rate",
    "avg_approval_days", "approval_delay_rate",
)


def build_supplier_scorecard(supplier_month: pd.DataFrame) -> list[dict]:
    """Build supplier summaries without inventing missing performance values.

    Totals are summed across available monthly rows. Rate/average fields are
    reported for the latest month with data, alongside the month and coverage
    count. The caller should label those metrics as latest-month values.
    """
    if not isinstance(supplier_month, pd.DataFrame):
        raise TypeError("supplier_month must be a pandas DataFrame.")
    if supplier_month.empty:
        return []
    missing = _REQUIRED_COLUMNS - set(supplier_month.columns)
    if missing:
        raise ValueError(
            "Supplier monthly data is missing required columns: "
            + ", ".join(sorted(missing))
        )

    frame = supplier_month.copy()
    frame["supplier"] = frame["supplier"].astype("string").str.strip()
    frame["po_month"] = frame["po_month"].astype("string").str.strip()
    frame = frame[
        frame["supplier"].notna()
        & frame["supplier"].ne("")
        & frame["po_month"].notna()
        & frame["po_month"].ne("")
    ]
    if frame.empty:
        return []

    results = []
    for supplier, group in frame.groupby("supplier", sort=True):
        group = group.sort_values("po_month", kind="stable")
        latest = group.iloc[-1]
        summary = {
            "supplier": str(supplier),
            "months_observed": int(group["po_month"].nunique()),
            "latest_month": str(latest["po_month"]),
            "total_orders": None,
            "total_spend": None,
            "total_late_orders": None,
            "total_delivery_observed_orders": None,
            "total_short_units": None,
            "total_eligible_receipt_orders": None,
            "total_orders_with_shortage": None,
            "total_price_variance_orders": None,
            "total_slow_approval_orders": None,
            "total_short_delivery_exposure": None,
            "total_price_variance_exposure": None,
            "total_potential_exposure": None,
            "latest_month_metrics": {},
            "metric_coverage": {},
        }
        output_names = {
            "orders": "total_orders",
            "spend": "total_spend",
            "late_orders": "total_late_orders",
            "delivery_observed_orders": "total_delivery_observed_orders",
            "short_units": "total_short_units",
            "eligible_receipt_orders": "total_eligible_receipt_orders",
            "orders_with_shortage": "total_orders_with_shortage",
            "price_variance_orders": "total_price_variance_orders",
            "slow_approval_orders": "total_slow_approval_orders",
            "short_delivery_exposure": "total_short_delivery_exposure",
            "price_variance_exposure": "total_price_variance_exposure",
            "potential_exposure": "total_potential_exposure",
        }
        for field, output in output_names.items():
            if field not in group.columns:
                continue
            values = pd.to_numeric(group[field], errors="coerce")
            # A zero count is meaningful only when the relevant control had
            # observable evidence. No delivery observations must not become
            # "zero late orders"; no eligible receipts must not become "zero
            # short units" or "zero short-delivery exposure".
            if field == "late_orders":
                if "delivery_observed_orders" in group.columns:
                    coverage = pd.to_numeric(
                        group["delivery_observed_orders"], errors="coerce"
                    )
                    values = values.where(coverage.gt(0))
                else:
                    values = pd.Series(float("nan"), index=group.index)
            if field in {"short_units", "orders_with_shortage", "short_delivery_exposure"}:
                if "eligible_receipt_orders" in group.columns:
                    coverage = pd.to_numeric(
                        group["eligible_receipt_orders"], errors="coerce"
                    )
                    values = values.where(coverage.gt(0))
                else:
                    values = pd.Series(float("nan"), index=group.index)
            summary[output] = float(values.sum()) if values.notna().any() else None

        for field in _LATEST_FIELDS:
            if field not in group.columns:
                summary["latest_month_metrics"][field] = None
                summary["metric_coverage"][field] = 0
                continue
            values = pd.to_numeric(group[field], errors="coerce")
            valid = values.dropna()
            summary["metric_coverage"][field] = int(valid.shape[0])
            summary["latest_month_metrics"][field] = (
                float(latest[field]) if pd.notna(latest[field]) else None
            )

        results.append(summary)
    return results

def source_order_ids(
    frame: pd.DataFrame,
    mask: pd.Series | None = None,
    id_column: str = "po_id",
) -> list[str]:
    """Return stable, nonblank source identifiers for metric traceability.

    Missing identifiers remain unavailable; dataframe row positions are never
    substituted for business identifiers.
    """
    if not isinstance(frame, pd.DataFrame) or id_column not in frame.columns:
        return []
    selected = frame if mask is None else frame.loc[mask.reindex(frame.index, fill_value=False)]
    values = selected[id_column].dropna().astype(str).str.strip()
    return sorted({value for value in values if value and value.casefold() not in {"nan", "none", "null"}})

def delivery_coverage_labels(orders, observed_orders, late_orders) -> dict[str, str]:
    """Describe delivery evidence coverage separately from observed performance."""
    def number(value):
        try:
            result = float(value)
            return result if pd.notna(result) else None
        except (TypeError, ValueError):
            return None

    total = number(orders)
    observed = number(observed_orders)
    late = number(late_orders)
    if total is None or total < 0:
        coverage = "Order denominator unavailable"
    elif observed is None or observed < 0:
        coverage = "Delivery evidence unavailable"
    elif observed == 0:
        coverage = "Not assessable — no delivery-date evidence"
    elif observed > total:
        coverage = "Coverage exceeds order count — review source mapping"
    elif observed < total:
        coverage = f"Partial evidence ({observed:g} of {total:g} orders)"
    else:
        coverage = "Evidence recorded for all represented orders"

    if observed is None or observed <= 0 or late is None or late < 0:
        assessment = "Not assessable from available delivery evidence"
    elif late > 0:
        assessment = f"{late:g} late delivery/deliveries recorded"
    else:
        assessment = "No late deliveries observed in recorded evidence"
    return {"coverage": coverage, "assessment": assessment}
