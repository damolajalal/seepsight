"""Conservative demand projection from consecutive, dated company usage history."""
from __future__ import annotations

import pandas as pd


def forecast_demand(usage: pd.DataFrame, periods: int = 1) -> dict:
    """Project next monthly demand using the mean of the last three complete observed months.

    This is a baseline projection, not a seasonality-aware or causal forecast.
    """
    metrics = {
        "records": 0, "products_forecast": 0, "insufficient_history": 0,
        "invalid_usage": 0, "ambiguous_products": 0, "missing_dates": 0,
        "missing_identifiers": 0,
    }
    empty = pd.DataFrame(columns=[
        "product_id", "product", "unit", "history_months",
        "average_monthly_demand", "forecast_period", "forecast_quantity",
        "method", "evidence",
    ])
    if not isinstance(usage, pd.DataFrame) or usage.empty:
        return {"summary": "Demand forecasting is inconclusive: no company usage history is available.", "table": empty, "metrics": metrics}
    if not isinstance(periods, int) or periods < 1 or periods > 6:
        return {"summary": "Forecast horizon must be an explicitly selected whole number from 1 to 6 months.", "table": empty, "metrics": metrics}
    id_col = next((c for c in ("product_id", "sku", "item_code") if c in usage.columns), None)
    date_col = next((c for c in ("usage_date", "transaction_date", "issue_date", "date") if c in usage.columns), None)
    qty_col = next((c for c in ("quantity_used", "quantity_consumed", "issued_quantity", "consumed_quantity") if c in usage.columns), None)
    if not id_col or not date_col or not qty_col:
        return {"summary": "Demand forecasting requires product identifiers, dated consumption records and recorded quantities.", "table": empty, "metrics": metrics}
    work = usage.copy()
    work["_id"] = work[id_col].astype("string").str.strip()
    work["_date"] = pd.to_datetime(work[date_col], errors="coerce")
    work["_qty"] = pd.to_numeric(work[qty_col], errors="coerce")
    metrics["records"] = int(len(work))
    metrics["missing_identifiers"] = int(work["_id"].isna().sum() + work["_id"].eq("").sum())
    metrics["missing_dates"] = int(work["_date"].isna().sum())
    metrics["invalid_usage"] = int((work["_qty"].isna() | (work["_qty"] < 0)).sum())
    work = work[
        work["_id"].notna() & work["_id"].ne("") &
        work["_date"].notna() & work["_qty"].notna() & (work["_qty"] >= 0)
    ].copy()
    location_col = "warehouse" if "warehouse" in work.columns else None
    if location_col:
        work["_location"] = work[location_col].astype("string").fillna("").str.strip()
    else:
        work["_location"] = ""
    unit_col = next((c for c in ("unit", "uom", "unit_of_measure") if c in work.columns), None)
    rows = []
    for (product_id, location), group in work.groupby(["_id", "_location"], dropna=False, sort=False):
        if unit_col:
            units = group[unit_col].dropna().astype(str).str.strip().str.casefold().unique()
            if len(units) > 1:
                metrics["ambiguous_products"] += 1
                continue
        monthly = group.assign(_month=group["_date"].dt.to_period("M")).groupby("_month")["_qty"].sum().sort_index()
        if len(monthly) < 3:
            metrics["insufficient_history"] += 1
            continue
        last_three = monthly.iloc[-3:]
        expected = pd.period_range(end=last_three.index[-1], periods=3, freq="M")
        if not last_three.index.equals(expected):
            metrics["insufficient_history"] += 1
            continue
        baseline = float(last_three.mean())
        next_month = monthly.index[-1] + 1
        for offset in range(periods):
            target = next_month + offset
            rows.append({
                "product_id": str(product_id),
                "product": str(group.iloc[-1].get("product", group.iloc[-1].get("item_name", ""))),
                "warehouse": str(location),
                "unit": str(group.iloc[-1].get(unit_col, "")) if unit_col else "",
                "history_months": 3,
                "average_monthly_demand": round(baseline, 2),
                "forecast_period": str(target),
                "forecast_quantity": round(baseline, 2),
                "method": "Three-month trailing mean; held constant across requested horizon",
                "evidence": "Derived from three consecutive recorded consumption months. No seasonal adjustment, trend extrapolation, or causal drivers are assumed.",
            })
        metrics["products_forecast"] += 1
    table = pd.DataFrame(rows)
    summary = (
        f"Produced {len(table)} monthly projection rows for {metrics['products_forecast']} product/location series using three consecutive recorded months. "
        f"{metrics['insufficient_history']} series lacked sufficient consecutive history, {metrics['invalid_usage']} rows had invalid quantities, "
        f"{metrics['missing_dates']} lacked usable dates, {metrics['missing_identifiers']} lacked product identifiers, and "
        f"{metrics['ambiguous_products']} series had conflicting units. "
        "These are baseline estimates, not commitments or seasonality-aware forecasts; the projection holds the recent three-month mean constant."
    )
    return {"summary": summary, "table": table, "metrics": metrics}


def format_demand_forecast(result: dict) -> str:
    return str(result.get("summary") or "Demand forecast unavailable.")
