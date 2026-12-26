"""Conservative excess-stock detection using explicit company stock limits."""
from __future__ import annotations

import pandas as pd


_COLUMNS = [
    "product_id", "product", "warehouse", "quantity_on_hand",
    "maximum_stock_level", "excess_quantity", "unit", "evidence",
]


def analyse_excess_stock(inventory: pd.DataFrame) -> dict:
    """Flag stock above an explicitly recorded maximum; never invent a threshold."""
    metrics = {
        "records": 0, "evaluated_records": 0, "excess_records": 0,
        "excess_quantity": 0.0, "missing_stock_quantity": 0,
        "missing_maximum": 0, "invalid_values": 0,
        "unit_mismatches": 0, "ambiguous_records": 0,
    }
    if not isinstance(inventory, pd.DataFrame) or inventory.empty:
        return {
            "summary": "No company inventory records are available for excess-stock analysis.",
            "table": pd.DataFrame(columns=_COLUMNS), "metrics": metrics,
        }
    qty_col = next((c for c in ("quantity_on_hand", "stock_on_hand", "available_quantity") if c in inventory.columns), None)
    max_col = next((c for c in ("maximum_stock_level", "max_stock_level", "approved_max_stock", "target_max_stock") if c in inventory.columns), None)
    if not qty_col or not max_col:
        return {
            "summary": "Excess-stock analysis is inconclusive: current stock quantity and an explicit company maximum-stock level are required. No default threshold is assumed.",
            "table": pd.DataFrame(columns=_COLUMNS),
            "metrics": {**metrics, "records": int(len(inventory)),
                        "missing_stock_quantity": int(len(inventory)) if not qty_col else 0,
                        "missing_maximum": int(len(inventory)) if not max_col else 0},
        }

    work = inventory.copy()
    work["_qty"] = pd.to_numeric(work[qty_col], errors="coerce")
    work["_max"] = pd.to_numeric(work[max_col], errors="coerce")
    unit_col = next((c for c in ("unit", "uom", "unit_of_measure") if c in work.columns), None)
    max_unit_col = next((c for c in ("maximum_stock_unit", "max_stock_unit", "limit_unit") if c in work.columns), None)
    key_cols = [c for c in ("product_id", "warehouse") if c in work.columns]
    if key_cols:
        kept = []
        for _, group in work.groupby(key_cols, dropna=False, sort=False):
            if len(group) > 1 and len(group[["_qty", "_max"]].drop_duplicates()) > 1:
                metrics["ambiguous_records"] += len(group)
                continue
            kept.append(group.iloc[0])
        work = pd.DataFrame(kept, columns=work.columns) if kept else work.iloc[0:0].copy()

    metrics["records"] = int(len(work))
    rows = []
    for _, record in work.iterrows():
        qty, maximum = record["_qty"], record["_max"]
        if pd.isna(qty):
            metrics["missing_stock_quantity"] += 1
            continue
        if pd.isna(maximum):
            metrics["missing_maximum"] += 1
            continue
        if qty < 0 or maximum < 0:
            metrics["invalid_values"] += 1
            continue
        unit = str(record.get(unit_col, "")).strip() if unit_col else ""
        max_unit = str(record.get(max_unit_col, "")).strip() if max_unit_col else ""
        if unit and max_unit and unit.casefold() != max_unit.casefold():
            metrics["unit_mismatches"] += 1
            continue
        if (unit and not max_unit) or (max_unit and not unit):
            metrics["unit_mismatches"] += 1
            continue
        excess = max(float(qty) - float(maximum), 0.0)
        metrics["evaluated_records"] += 1
        if excess <= 0:
            continue
        metrics["excess_records"] += 1
        metrics["excess_quantity"] += excess
        rows.append({
            "product_id": str(record.get("product_id", "")),
            "product": str(record.get("product", record.get("item_name", ""))),
            "warehouse": str(record.get("warehouse", "")),
            "quantity_on_hand": float(qty),
            "maximum_stock_level": float(maximum),
            "excess_quantity": excess,
            "unit": unit or max_unit,
            "evidence": "Excess is measured only against the explicit maximum-stock level recorded in the company inventory data.",
        })
    metrics["excess_quantity"] = round(metrics["excess_quantity"], 2)
    table = pd.DataFrame(rows, columns=_COLUMNS)
    summary = (
        f"Evaluated {metrics['evaluated_records']} inventory records against explicit company maximum-stock levels; "
        f"{metrics['excess_records']} exceed those limits by {metrics['excess_quantity']:g} recorded units. "
        f"{metrics['missing_stock_quantity']} lacked stock quantities, {metrics['missing_maximum']} lacked maximum levels, "
        f"{metrics['invalid_values']} had invalid values, {metrics['unit_mismatches']} had incompatible or incomplete units, "
        f"and {metrics['ambiguous_records']} rows belonged to conflicting product/location records. "
        "This is a stock-policy exception for review, not proof of waste or financial loss."
    )
    return {"summary": summary, "table": table, "metrics": metrics}


def format_excess_stock(result: dict) -> str:
    return str(result.get("summary") or "Excess-stock analysis result unavailable.")
