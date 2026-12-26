"""Expiry-date intelligence for stock lots with explicit expiry evidence."""
from __future__ import annotations

import pandas as pd


_COLUMNS = [
    "product_id", "product", "warehouse", "batch_id", "quantity_on_hand",
    "expiry_date", "days_to_expiry", "status", "evidence",
]


def analyse_expiry(inventory: pd.DataFrame, as_of=None) -> dict:
    """Identify expired and approaching-expiry lots without assuming warning bands."""
    metrics = {
        "records": 0, "evaluated_lots": 0, "expired_lots": 0,
        "expires_today": 0, "future_expiry_lots": 0,
        "missing_expiry_date": 0, "invalid_quantity": 0,
        "ambiguous_lots": 0, "expired_quantity": 0.0,
        "expires_today_quantity": 0.0,
    }
    if not isinstance(inventory, pd.DataFrame) or inventory.empty:
        return {
            "summary": "No inventory lot records are available for expiry analysis.",
            "table": pd.DataFrame(columns=_COLUMNS), "metrics": metrics,
        }
    expiry_col = next((c for c in ("expiry_date", "expiration_date", "best_before_date", "use_by_date") if c in inventory.columns), None)
    qty_col = next((c for c in ("quantity_on_hand", "stock_on_hand", "remaining_quantity", "quantity") if c in inventory.columns), None)
    if not expiry_col or not qty_col:
        return {
            "summary": "Expiry analysis is inconclusive: explicit lot expiry dates and current stock quantities are required. Manufacture dates and PO dates are not expiry dates.",
            "table": pd.DataFrame(columns=_COLUMNS),
            "metrics": {**metrics, "records": int(len(inventory)),
                        "missing_expiry_date": int(len(inventory)) if not expiry_col else 0,
                        "invalid_quantity": int(len(inventory)) if not qty_col else 0},
        }

    today = pd.Timestamp(as_of).normalize() if as_of is not None else pd.Timestamp.today().normalize()
    work = inventory.copy()
    work["_expiry"] = pd.to_datetime(work[expiry_col], errors="coerce")
    work["_quantity"] = pd.to_numeric(work[qty_col], errors="coerce")
    identity = [c for c in ("product_id", "warehouse", "batch_id") if c in work.columns]
    if "batch_id" in identity:
        retained = []
        for _, group in work.groupby(identity, dropna=False, sort=False):
            if len(group[["_expiry", "_quantity"]].drop_duplicates()) > 1:
                metrics["ambiguous_lots"] += 1
                continue
            retained.append(group.iloc[0])
        work = pd.DataFrame(retained, columns=work.columns) if retained else work.iloc[0:0].copy()

    metrics["records"] = int(len(work))
    rows = []
    for _, record in work.iterrows():
        expiry = record["_expiry"]
        quantity = record["_quantity"]
        if pd.isna(expiry):
            metrics["missing_expiry_date"] += 1
            continue
        if pd.isna(quantity) or quantity < 0:
            metrics["invalid_quantity"] += 1
            continue
        expiry = pd.Timestamp(expiry).normalize()
        days = int((expiry - today).days)
        if days < 0:
            status = "Expired — review immediately"
            metrics["expired_lots"] += 1
            metrics["expired_quantity"] += float(quantity)
        elif days == 0:
            status = "Expires today — review"
            metrics["expires_today"] += 1
            metrics["expires_today_quantity"] += float(quantity)
        else:
            status = "Future expiry — no configured warning band"
            metrics["future_expiry_lots"] += 1
        metrics["evaluated_lots"] += 1
        rows.append({
            "product_id": str(record.get("product_id", "")),
            "product": str(record.get("product", record.get("item_name", ""))),
            "warehouse": str(record.get("warehouse", "")),
            "batch_id": str(record.get("batch_id", "")),
            "quantity_on_hand": float(quantity),
            "expiry_date": str(expiry.date()),
            "days_to_expiry": days,
            "status": status,
            "evidence": "Status is calculated from the recorded lot expiry date and current stock quantity. No future warning window is assumed.",
        })
    table = pd.DataFrame(rows, columns=_COLUMNS)
    metrics["expired_quantity"] = round(metrics["expired_quantity"], 2)
    metrics["expires_today_quantity"] = round(metrics["expires_today_quantity"], 2)
    summary = (
        f"Evaluated {metrics['evaluated_lots']} stock lots: {metrics['expired_lots']} are past their recorded expiry date "
        f"({metrics['expired_quantity']:g} recorded units), {metrics['expires_today']} expire today "
        f"({metrics['expires_today_quantity']:g} recorded units), and {metrics['future_expiry_lots']} have future expiry dates. "
        f"{metrics['missing_expiry_date']} lack expiry dates, {metrics['invalid_quantity']} have invalid quantities, "
        f"and {metrics['ambiguous_lots']} lots have conflicting records. "
        "Future warning bands are not applied unless the company configures them; expired stock is flagged for review, not automatically written off."
    )
    return {"summary": summary, "table": table, "metrics": metrics}


def format_expiry_analysis(result: dict) -> str:
    return str(result.get("summary") or "Expiry analysis result unavailable.")
