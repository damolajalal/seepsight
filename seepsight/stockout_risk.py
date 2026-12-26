"""Evidence-based stockout risk from dated consumption and stock snapshots."""
from __future__ import annotations

import pandas as pd


_COLUMNS = [
    "product_id", "product", "warehouse", "stock_on_hand",
    "average_daily_usage", "estimated_days_of_cover", "projected_stockout_date", "lead_time_days",
    "unit", "evidence",
]


def analyse_stockout_risk(stock: pd.DataFrame, usage: pd.DataFrame) -> dict:
    """Estimate days of cover only from dated usage and a dated current-stock snapshot."""
    metrics = {
        "stock_records": 0, "evaluated_products": 0, "insufficient_usage": 0,
        "missing_snapshot_date": 0, "invalid_stock": 0, "invalid_usage": 0,
        "unit_mismatches": 0, "ambiguous_stock_records": 0,
        "zero_usage_products": 0, "within_lead_time_products": 0, "missing_lead_time": 0,
    }
    if not isinstance(stock, pd.DataFrame) or stock.empty or not isinstance(usage, pd.DataFrame) or usage.empty:
        return {
            "summary": "Stockout risk is inconclusive: both dated current-stock snapshots and dated consumption records are required.",
            "table": pd.DataFrame(columns=_COLUMNS), "metrics": metrics,
        }

    stock_id = next((c for c in ("product_id", "sku", "item_code") if c in stock.columns), None)
    usage_id = next((c for c in ("product_id", "sku", "item_code") if c in usage.columns), None)
    stock_qty = next((c for c in ("quantity_on_hand", "stock_on_hand", "available_quantity") if c in stock.columns), None)
    usage_qty = next((c for c in ("quantity_used", "quantity_consumed", "issued_quantity", "consumed_quantity") if c in usage.columns), None)
    snapshot_col = next((c for c in ("snapshot_date", "as_of_date", "stock_date") if c in stock.columns), None)
    usage_date_col = next((c for c in ("usage_date", "transaction_date", "issue_date", "date") if c in usage.columns), None)
    required = (stock_id, usage_id, stock_qty, usage_qty, snapshot_col, usage_date_col)
    if not all(required):
        return {
            "summary": "Stockout risk is inconclusive: matching product identifiers, stock quantity, snapshot date, usage quantity and usage date are required.",
            "table": pd.DataFrame(columns=_COLUMNS),
            "metrics": {**metrics, "stock_records": int(len(stock))},
        }

    stock_work = stock.copy()
    usage_work = usage.copy()
    stock_work["_id"] = stock_work[stock_id].astype("string").str.strip()
    usage_work["_id"] = usage_work[usage_id].astype("string").str.strip()
    stock_work["_qty"] = pd.to_numeric(stock_work[stock_qty], errors="coerce")
    stock_work["_snapshot"] = pd.to_datetime(stock_work[snapshot_col], errors="coerce")
    usage_work["_used"] = pd.to_numeric(usage_work[usage_qty], errors="coerce")
    usage_work["_date"] = pd.to_datetime(usage_work[usage_date_col], errors="coerce")
    stock_loc = "warehouse" if "warehouse" in stock_work.columns and "warehouse" in usage_work.columns else None
    if stock_loc:
        stock_work["_location"] = stock_work["warehouse"].astype("string").str.strip()
        usage_work["_location"] = usage_work["warehouse"].astype("string").str.strip()
    else:
        stock_work["_location"] = ""
        usage_work["_location"] = ""
    lead_col = next((c for c in ("lead_time_days", "replenishment_lead_time_days") if c in stock_work.columns), None)
    stock_work["_lead"] = pd.to_numeric(stock_work[lead_col], errors="coerce") if lead_col else pd.NA
    stock_unit = next((c for c in ("unit", "uom", "unit_of_measure") if c in stock_work.columns), None)
    usage_unit = next((c for c in ("unit", "uom", "unit_of_measure") if c in usage_work.columns), None)
    metrics["stock_records"] = int(len(stock_work))
    rows = []

    for _, group in stock_work.groupby(["_id", "_location"], dropna=False, sort=False):
        if len(group) > 1:
            distinct = group[["_qty", "_snapshot"]].drop_duplicates()
            if len(distinct) > 1:
                metrics["ambiguous_stock_records"] += 1
                continue
        record = group.iloc[0]
        product_id = str(record["_id"])
        location = str(record["_location"])
        qty = record["_qty"]
        snapshot = record["_snapshot"]
        if pd.isna(qty) or qty < 0:
            metrics["invalid_stock"] += 1
            continue
        if pd.isna(snapshot):
            metrics["missing_snapshot_date"] += 1
            continue
        relevant = usage_work[usage_work["_id"] == record["_id"]]
        if stock_loc:
            relevant = relevant[relevant["_location"] == record["_location"]]
        relevant = relevant.copy()
        if stock_unit and usage_unit:
            su = str(record.get(stock_unit, "")).strip()
            if not su or relevant[usage_unit].isna().any() or (relevant[usage_unit].astype(str).str.strip().str.casefold() != su.casefold()).any():
                metrics["unit_mismatches"] += 1
                continue
        elif stock_unit or usage_unit:
            metrics["unit_mismatches"] += 1
            continue
        relevant = relevant[(relevant["_date"].notna()) & (relevant["_date"] <= snapshot) & (relevant["_used"].notna())]
        if relevant.empty:
            metrics["insufficient_usage"] += 1
            continue
        if (relevant["_used"] < 0).any():
            metrics["invalid_usage"] += 1
            continue
        first_day = relevant["_date"].min().normalize()
        last_day = relevant["_date"].max().normalize()
        observed_days = int((last_day - first_day).days) + 1
        total_used = float(relevant["_used"].sum())
        if observed_days <= 0:
            metrics["insufficient_usage"] += 1
            continue
        average = total_used / observed_days
        metrics["evaluated_products"] += 1
        if average <= 0:
            metrics["zero_usage_products"] += 1
            continue
        cover = float(qty) / average
        projected = (pd.Timestamp(snapshot).normalize() + pd.Timedelta(days=cover)).date()
        lead_time = record["_lead"]
        if pd.isna(lead_time) or lead_time < 0:
            metrics["missing_lead_time"] += 1
        elif cover <= float(lead_time):
            metrics["within_lead_time_products"] += 1
        rows.append({
            "product_id": product_id,
            "product": str(record.get("product", record.get("item_name", ""))),
            "warehouse": location,
            "stock_on_hand": float(qty),
            "average_daily_usage": round(average, 4),
            "estimated_days_of_cover": round(cover, 2),
            "projected_stockout_date": str(projected),
            "lead_time_days": float(lead_time) if not pd.isna(lead_time) and lead_time >= 0 else None,
            "unit": str(record.get(stock_unit, "")) if stock_unit else "",
            "evidence": f"Usage of {total_used:g} recorded units across {observed_days} calendar days; projection assumes this observed average continues and is not a demand forecast.",
        })

    table = pd.DataFrame(rows, columns=_COLUMNS)
    summary = (
        f"Estimated days of cover for {metrics['evaluated_products']} product/location records from dated usage and stock snapshots. "
        f"{metrics['within_lead_time_products']} have estimated cover no greater than their recorded replenishment lead time; "
        f"{metrics['insufficient_usage']} lacked usable usage history, {metrics['missing_snapshot_date']} lacked snapshot dates, "
        f"{metrics['invalid_stock']} had invalid stock, {metrics['invalid_usage']} had invalid usage, "
        f"{metrics['unit_mismatches']} had incompatible or incomplete units, and "
        f"{metrics['ambiguous_stock_records']} had conflicting stock snapshots, and {metrics['missing_lead_time']} lacked an explicit replenishment lead time. "
        "A stockout warning is raised only when estimated cover is no greater than the recorded lead time; projections assume observed usage continues and do not account for seasonality or confirmed incoming replenishment."
    )
    return {"summary": summary, "table": table, "metrics": metrics}


def format_stockout_risk(result: dict) -> str:
    return str(result.get("summary") or "Stockout risk result unavailable.")
