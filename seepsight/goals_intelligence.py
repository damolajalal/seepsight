"""Company goals and evidence-backed procurement performance metrics."""
from __future__ import annotations

import math
import pandas as pd

from seepsight import reorder_planner


GOAL_METRICS = {
    "total_spend": {
        "label": "Purchasing spend",
        "unit": "amount",
        "direction": "lower",
        "description": "Total recorded purchasing spend in the active analysis.",
    },
    "on_time_delivery_rate": {
        "label": "On-time delivery rate",
        "unit": "percent",
        "direction": "higher",
        "description": "Orders delivered on time divided by orders with recorded delivery timing.",
    },
    "short_delivery_rate": {
        "label": "Short-delivery rate",
        "unit": "percent",
        "direction": "lower",
        "description": "Orders with a shortage divided by orders with an eligible, confirmed receipt.",
    },
    "supplier_price_variance_orders": {
        "label": "Supplier price-variance orders",
        "unit": "count",
        "direction": "lower",
        "description": "Orders flagged with a price variance in the supplier performance analysis.",
    },
    "latest_recorded_unit_price": {
        "label": "Latest recorded item price",
        "unit": "amount",
        "direction": "lower",
        "description": "Latest recorded price for one item, unit, currency and source type.",
    },
    "payment_discrepancies": {
        "label": "Payment and invoice discrepancies",
        "unit": "count",
        "direction": "lower",
        "description": "Payment, invoice and receipt control findings in the active analysis.",
    },
    "items_at_reorder_point": {
        "label": "Items at or below reorder point",
        "unit": "count",
        "direction": "lower",
        "description": "Inventory rows at or below a recorded reorder level.",
    },
}


def _number(value):
    try:
        result = float(pd.to_numeric(pd.Series([value]), errors="coerce").iloc[0])
    except (TypeError, ValueError, OverflowError):
        return None
    return result if math.isfinite(result) else None


def _sum_column(frame, column):
    if not isinstance(frame, pd.DataFrame) or frame.empty or column not in frame:
        return None
    values = pd.to_numeric(frame[column], errors="coerce")
    return float(values.sum()) if values.notna().any() else None


def derive_workspace_metrics(workspace):
    """Derive current goal metrics from available analysis evidence only."""
    workspace = workspace if isinstance(workspace, dict) else {}
    metrics = {
        key: {"value": None, "available": False, "evidence": "Required source data is not available."}
        for key in GOAL_METRICS
    }

    supplier_month = workspace.get("supplier_month")
    spend = _sum_column(supplier_month, "spend")
    if spend is not None:
        metrics["total_spend"] = {
            "value": spend, "available": True,
            "evidence": "Sum of recorded monthly supplier spend in the active analysis.",
        }

    if isinstance(supplier_month, pd.DataFrame) and not supplier_month.empty:
        delivery_observed = _sum_column(supplier_month, "delivery_observed_orders")
        late = _sum_column(supplier_month, "late_orders")
        if (
            delivery_observed is not None and late is not None
            and delivery_observed > 0 and 0 <= late <= delivery_observed
        ):
            on_time = delivery_observed - late
            metrics["on_time_delivery_rate"] = {
                "value": on_time / delivery_observed * 100,
                "available": True,
                "evidence": (
                    f"Calculated from {on_time:g} on-time and {late:g} late orders "
                    f"among {delivery_observed:g} orders with recorded delivery timing."
                ),
            }

        shortages = _sum_column(supplier_month, "orders_with_shortage")
        eligible_receipts = _sum_column(supplier_month, "eligible_receipt_orders")
        if (
            shortages is not None and eligible_receipts is not None
            and eligible_receipts > 0 and 0 <= shortages <= eligible_receipts
        ):
            metrics["short_delivery_rate"] = {
                "value": shortages / eligible_receipts * 100,
                "available": True,
                "evidence": (
                    f"Calculated from {shortages:g} orders with recorded shortages "
                    f"across {eligible_receipts:g} eligible, confirmed receipt orders."
                ),
            }

            price_variance_orders = _sum_column(supplier_month, "price_variance_orders")
            if price_variance_orders is not None:
                metrics["supplier_price_variance_orders"] = {
                    "value": price_variance_orders,
                    "available": True,
                    "evidence": "Sum of supplier orders flagged for price variance in the active analysis.",
                }

    findings = workspace.get("findings")
    payment_types = {
        "Invoice quantity exceeds accepted receipt",
        "Invoice price above PO price",
        "Duplicate invoice",
        "Duplicate payment reference",
        "Payment without matching invoice",
        "Payments exceed invoice amount",
    }
    if isinstance(findings, pd.DataFrame) and "finding_type" in findings.columns:
        count = int(findings["finding_type"].astype("string").isin(payment_types).sum())
        metrics["payment_discrepancies"] = {
            "value": count, "available": True,
            "evidence": "Count of invoice, receipt and payment control findings in the active analysis.",
        }

    inventory = workspace.get("inventory")
    if not isinstance(inventory, pd.DataFrame) or inventory.empty:
        inventory = None
        supplemental = workspace.get("supplemental_tables", {})
        if isinstance(supplemental, dict):
            for name, frame in supplemental.items():
                key = str(name).strip().casefold().replace("-", "_").replace(" ", "_")
                if key in {"inventory", "stock", "stock_levels", "inventory_levels"} and isinstance(frame, pd.DataFrame):
                    inventory = frame
                    break
    if isinstance(inventory, pd.DataFrame) and not inventory.empty and "stock_on_hand" in inventory.columns:
        try:
            plans = reorder_planner.build_reorder_plan(inventory)
        except (TypeError, ValueError):
            plans = []
        assessable = [
            row for row in plans
            if row.get("status") in {"reorder", "healthy"}
        ]
        if assessable:
            count = sum(row["status"] == "reorder" for row in assessable)
            metrics["items_at_reorder_point"] = {
                "value": count, "available": True,
                "evidence": (
                    f"Compared stock with calculated or recorded reorder points for "
                    f"{len(assessable)} inventory rows using the Reorder Planner rules."
                ),
            }
    return metrics


def derive_latest_recorded_price(history, item, unit, currency, source_type):
    """Return the latest compatible recorded price for one explicit price context."""
    if not isinstance(history, (list, tuple)):
        history = []
    item_key = str(item or "").strip().casefold()
    unit_key = str(unit or "").strip()
    currency_key = str(currency or "").strip().upper()
    source_key = str(source_type or "").strip().lower()
    if not item_key or not unit_key or not currency_key or not source_key:
        return {"value": None, "available": False, "evidence": "Item, unit, currency and source type are required."}

    candidates = []
    for record in history:
        if not isinstance(record, dict):
            continue
        if str(record.get("item") or "").strip().casefold() != item_key:
            continue
        if str(record.get("unit") or "").strip() != unit_key:
            continue
        if str(record.get("currency") or "").strip().upper() != currency_key:
            continue
        if str(record.get("source_type") or "").strip().lower() != source_key:
            continue
        price = _number(record.get("price"))
        observed_on = record.get("observed_on")
        if price is None or price <= 0 or observed_on is None:
            continue
        candidates.append((str(observed_on), price, record))
    if not candidates:
        return {
            "value": None, "available": False,
            "evidence": "No compatible price records are available for this exact item, unit, currency and source type.",
        }
    candidates.sort(key=lambda row: row[0], reverse=True)
    date_text, price, record = candidates[0]
    return {
        "value": price, "available": True, "observed_on": date_text,
        "evidence": f"Latest {source_key.replace('_', ' ')} record for {item} ({unit}, {currency}) dated {date_text}.",
    }


def evaluate_goal(goal, current_value):
    """Calculate progress and gap; do not invent a current value when unavailable."""
    if not isinstance(goal, dict):
        raise TypeError("goal must be a dictionary.")
    metric = goal.get("metric")
    if metric not in GOAL_METRICS:
        raise ValueError("The selected goal metric is not supported.")
    baseline = _number(goal.get("baseline"))
    target = _number(goal.get("target"))
    current = _number(current_value)
    direction = GOAL_METRICS[metric]["direction"]
    if baseline is None or target is None or baseline < 0 or target < 0:
        raise ValueError("Goal baseline and target must be finite, non-negative numbers.")
    if direction == "lower" and target >= baseline:
        raise ValueError("For this metric, the target must be lower than the baseline.")
    if direction == "higher" and target <= baseline:
        raise ValueError("For this metric, the target must be higher than the baseline.")
    if current is None or current < 0:
        return {
            "available": False, "progress_percent": None, "gap": None,
            "current": None, "achieved": False,
            "reason": "Current performance cannot be calculated from the available source data.",
        }
    span = abs(target - baseline)
    if direction == "lower":
        progress = (baseline - current) / span * 100
        gap = max(0.0, current - target)
        achieved = current <= target
    else:
        progress = (current - baseline) / span * 100
        gap = max(0.0, target - current)
        achieved = current >= target
    return {
        "available": True,
        "progress_percent": round(max(0.0, min(100.0, progress)), 1),
        "raw_progress_percent": round(progress, 1),
        "gap": gap,
        "current": current,
        "achieved": achieved,
        "reason": "Target achieved." if achieved else "Progress is measured against the baseline and target.",
    }
