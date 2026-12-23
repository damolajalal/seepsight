"""Evidence-based reorder calculations; missing usage/lead-time data stays unknown."""
from __future__ import annotations

import math
import pandas as pd


def _safe_text(value):
    return str(value).strip() if pd.notna(value) and str(value).strip() else ""


def _first_numeric(row, names):
    for name in names:
        if name in row.index:
            value = pd.to_numeric(pd.Series([row[name]]), errors="coerce").iloc[0]
            if pd.notna(value) and math.isfinite(float(value)):
                return float(value), name
    return None, None


def build_reorder_plan(
    inventory: pd.DataFrame,
    target_coverage_days: int = 30,
) -> list[dict]:
    """Calculate reorder points/quantities only from explicit, compatible inputs.

    Daily usage may be supplied directly or derived from quantity_issued divided
    by an explicit usage_period_days. Lead time and safety stock are in the
    inventory row. No inferred period or unit conversion is attempted.
    """
    if not isinstance(inventory, pd.DataFrame):
        raise TypeError("inventory must be a pandas DataFrame.")
    if not isinstance(target_coverage_days, int) or isinstance(target_coverage_days, bool) or not 1 <= target_coverage_days <= 365:
        raise ValueError("target_coverage_days must be an integer from 1 to 365.")
    if inventory.empty:
        return []
    if "stock_on_hand" not in inventory.columns:
        raise ValueError("Inventory data must include stock_on_hand.")

    plans = []
    for index, row in inventory.iterrows():
        stock, stock_field = _first_numeric(row, ("stock_on_hand",))
        usage, usage_field = _first_numeric(
            row, ("average_daily_usage", "avg_daily_usage", "daily_usage")
        )
        if usage is None:
            issued, issued_field = _first_numeric(row, ("quantity_issued",))
            period, period_field = _first_numeric(row, ("usage_period_days",))
            if issued is not None and period is not None and period > 0:
                usage = issued / period
                usage_field = f"{issued_field}/{period_field}"
        lead, lead_field = _first_numeric(row, ("lead_time_days", "supplier_lead_time_days"))
        safety, safety_field = _first_numeric(row, ("safety_stock",))
        reorder, reorder_field = _first_numeric(row, ("reorder_level",))

        product = next(
            (str(row.get(key)).strip() for key in ("product", "product_name", "product_id", "sku")
             if pd.notna(row.get(key)) and str(row.get(key)).strip()),
            f"Inventory row {index + 1}",
        )
        stock_valid = stock is not None and stock >= 0
        usage_valid = usage is not None and usage >= 0
        lead_valid = lead is not None and lead >= 0
        safety_valid = safety is not None and safety >= 0

        reorder_point = None
        if usage_valid and lead_valid and safety_valid:
            reorder_point = usage * lead + safety
        elif reorder is not None and reorder >= 0:
            reorder_point = reorder

        recommended_qty = None
        if stock_valid and usage_valid and safety_valid:
            target_stock = usage * target_coverage_days + safety
            recommended_qty = max(0.0, target_stock - stock)

        if not stock_valid:
            status = "insufficient_data"
            reason = "A valid non-negative stock-on-hand quantity is required."
        elif reorder_point is None:
            status = "insufficient_data"
            missing = []
            if not usage_valid:
                missing.append("average daily usage")
            if not lead_valid and reorder is None:
                missing.append("supplier lead time or recorded reorder level")
            if not safety_valid and usage_valid and lead_valid:
                missing.append("safety stock")
            reason = "Missing " + ", ".join(missing) + "; no reorder recommendation was calculated."
        elif stock <= reorder_point:
            status = "reorder"
            reason = "Recorded stock is at or below the calculated or supplied reorder point."
        else:
            status = "healthy"
            reason = "Recorded stock is above the reorder point."

        plans.append({
            "product": product,
            "warehouse": _safe_text(row.get("warehouse")),
            "stock_on_hand": stock,
            "average_daily_usage": usage,
            "lead_time_days": lead,
            "safety_stock": safety,
            "reorder_point": reorder_point,
            "recommended_order_qty": recommended_qty,
            "target_coverage_days": target_coverage_days,
            "status": status,
            "reason": reason,
            "usage_source": usage_field,
            "lead_time_source": lead_field,
            "safety_stock_source": safety_field,
            "reorder_point_source": reorder_field or (
                "calculated from usage, lead time and safety stock"
                if reorder_point is not None and usage_valid and lead_valid and safety_valid
                else None
            ),
            "unit": _safe_text(row.get("unit_of_measure")) or _safe_text(row.get("unit")),
            "as_of_date": row.get("as_of_date"),
        })
    return plans
