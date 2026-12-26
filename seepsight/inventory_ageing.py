"""Inventory age analysis based on dated stock or lot records."""
from __future__ import annotations

import pandas as pd


_COLUMNS = [
    "product_id", "product", "warehouse", "batch_id", "quantity_on_hand",
    "received_date", "age_days", "age_status", "evidence",
]


def analyse_inventory_ageing(inventory: pd.DataFrame, as_of=None) -> dict:
    """Calculate stock age only where a dated stock cohort can be identified.

    Requires received_date plus quantity_on_hand (or quantity). Does not infer
    age from an inventory snapshot date or purchase-order date.
    """
    metrics = {
        "records": 0, "measured_records": 0, "missing_receipt_date": 0,
        "invalid_quantity": 0, "future_receipt_dates": 0,
        "ambiguous_batches": 0, "total_measured_quantity": 0.0,
    }
    if not isinstance(inventory, pd.DataFrame) or inventory.empty:
        return {
            "summary": "No inventory or stock-lot records are available for ageing analysis.",
            "table": pd.DataFrame(columns=_COLUMNS), "metrics": metrics,
        }
    date_col = next((c for c in ("received_date", "stock_received_date", "lot_received_date") if c in inventory.columns), None)
    qty_col = next((c for c in ("quantity_on_hand", "stock_on_hand", "remaining_quantity", "quantity") if c in inventory.columns), None)
    if not date_col or not qty_col:
        return {
            "summary": "Inventory ageing is inconclusive: dated receipt evidence and a current stock quantity are required. Snapshot dates and PO dates are not substitutes for stock age.",
            "table": pd.DataFrame(columns=_COLUMNS),
            "metrics": {**metrics, "records": int(len(inventory)), "missing_receipt_date": int(len(inventory)) if not date_col else 0,
                        "invalid_quantity": int(len(inventory)) if not qty_col else 0},
        }

    today = pd.Timestamp(as_of).normalize() if as_of is not None else pd.Timestamp.today().normalize()
    work = inventory.copy()
    work["_received"] = pd.to_datetime(work[date_col], errors="coerce")
    work["_quantity"] = pd.to_numeric(work[qty_col], errors="coerce")
    key_cols = [c for c in ("product_id", "warehouse", "batch_id") if c in work.columns]
    if "batch_id" in key_cols:
        # Same batch may have repeated export rows; inconsistent date or quantity is ambiguous.
        grouped = []
        for key, group in work.groupby(key_cols, dropna=False, sort=False):
            if len(group) > 1:
                pairs = group[["_received", "_quantity"]].drop_duplicates()
                if len(pairs) > 1:
                    metrics["ambiguous_batches"] += 1
                    continue
            grouped.append(group.iloc[0])
        work = pd.DataFrame(grouped, columns=work.columns) if grouped else work.iloc[0:0].copy()

    metrics["records"] = int(len(work))
    rows = []
    for idx, record in work.iterrows():
        received = record["_received"]
        quantity = record["_quantity"]
        if pd.isna(received):
            metrics["missing_receipt_date"] += 1
            continue
        if pd.isna(quantity) or quantity < 0:
            metrics["invalid_quantity"] += 1
            continue
        received = pd.Timestamp(received).normalize()
        age = int((today - received).days)
        if age < 0:
            metrics["future_receipt_dates"] += 1
            continue
        metrics["measured_records"] += 1
        metrics["total_measured_quantity"] += float(quantity)
        rows.append({
            "product_id": str(record.get("product_id", "")),
            "product": str(record.get("product", record.get("item_name", ""))),
            "warehouse": str(record.get("warehouse", "")),
            "batch_id": str(record.get("batch_id", "")),
            "quantity_on_hand": float(quantity),
            "received_date": str(received.date()),
            "age_days": age,
            "age_status": "Measured",
            "evidence": "Age is measured from the recorded stock/lot receipt date; it is not inferred from the PO date or snapshot date.",
        })
    table = pd.DataFrame(rows, columns=_COLUMNS)
    ages = table["age_days"] if not table.empty else pd.Series(dtype="float64")
    metrics["total_measured_quantity"] = round(metrics["total_measured_quantity"], 2)
    metrics["median_age_days"] = round(float(ages.median()), 2) if not ages.empty else None
    metrics["oldest_age_days"] = int(ages.max()) if not ages.empty else None
    summary = (
        f"Measured age for {metrics['measured_records']} stock records, covering "
        f"{metrics['total_measured_quantity']:g} recorded units. "
        f"{metrics['missing_receipt_date']} lacked receipt dates, "
        f"{metrics['invalid_quantity']} had invalid quantities, "
        f"{metrics['future_receipt_dates']} had future receipt dates and "
        f"{metrics['ambiguous_batches']} batch groups had conflicting records. "
        "No ageing-risk band or obsolescence conclusion is applied without a configured company rule or demand evidence."
    )
    return {"summary": summary, "table": table, "metrics": metrics}


def format_inventory_ageing(result: dict) -> str:
    metrics = result.get("metrics", {})
    summary = str(result.get("summary") or "Inventory ageing result unavailable.")
    if metrics.get("median_age_days") is not None:
        summary += (
            f" Median measured age: {metrics['median_age_days']} days; "
            f"oldest measured stock: {metrics['oldest_age_days']} days."
        )
    return summary
