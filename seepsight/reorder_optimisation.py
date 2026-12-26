"""Evidence-first reorder planning from explicit stock, lead-time and usage records."""
from __future__ import annotations

import pandas as pd


def optimise_reorder(stock: pd.DataFrame, usage: pd.DataFrame) -> dict:
    """Calculate lead-time demand; recommend action only with explicit company thresholds."""
    metrics = {"products_reviewed": 0, "insufficient_evidence": 0, "unit_conflicts": 0,
               "invalid_records": 0, "reorder_candidates": 0}
    columns = ["product_id", "product", "warehouse", "unit", "stock_quantity",
               "average_daily_demand", "lead_time_days", "lead_time_demand",
               "recorded_reorder_point", "recorded_target_stock", "reorder_status",
               "suggested_order_quantity", "evidence"]
    empty = pd.DataFrame(columns=columns)
    if not isinstance(stock, pd.DataFrame) or stock.empty or not isinstance(usage, pd.DataFrame) or usage.empty:
        return {"summary": "Reorder optimisation is inconclusive: separate stock and dated usage records are required.", "table": empty, "metrics": metrics}
    id_col = next((c for c in ("product_id", "sku", "item_code") if c in stock.columns), None)
    qty_col = next((c for c in ("quantity_on_hand", "stock_on_hand", "available_quantity", "stock_quantity") if c in stock.columns), None)
    lead_col = next((c for c in ("lead_time_days", "replenishment_lead_time_days") if c in stock.columns), None)
    usage_id = next((c for c in ("product_id", "sku", "item_code") if c in usage.columns), None)
    date_col = next((c for c in ("usage_date", "transaction_date", "issue_date", "date") if c in usage.columns), None)
    usage_qty = next((c for c in ("quantity_used", "quantity_consumed", "issued_quantity", "consumed_quantity") if c in usage.columns), None)
    if not all((id_col, qty_col, lead_col, usage_id, date_col, usage_qty)):
        return {"summary": "Reorder planning requires product IDs, current stock quantities, explicit replenishment lead times, and dated consumption quantities.", "table": empty, "metrics": metrics}
    s = stock.copy()
    u = usage.copy()
    s["_id"] = s[id_col].astype("string").str.strip()
    s["_qty"] = pd.to_numeric(s[qty_col], errors="coerce")
    s["_lead"] = pd.to_numeric(s[lead_col], errors="coerce")
    snap_col = next((c for c in ("stock_date", "snapshot_date", "as_of_date", "date") if c in s.columns), None)
    s["_date"] = pd.to_datetime(s[snap_col], errors="coerce") if snap_col else pd.NaT
    u["_id"] = u[usage_id].astype("string").str.strip()
    u["_date"] = pd.to_datetime(u[date_col], errors="coerce")
    u["_qty"] = pd.to_numeric(u[usage_qty], errors="coerce")
    metrics["invalid_records"] = int((s["_qty"].isna() | (s["_qty"] < 0) | s["_lead"].isna() | (s["_lead"] < 0)).sum()
                                     + (u["_qty"].isna() | (u["_qty"] < 0) | u["_date"].isna()).sum())
    s = s[s["_id"].notna() & s["_id"].ne("") & s["_qty"].notna() & (s["_qty"] >= 0) & s["_lead"].notna() & (s["_lead"] >= 0)].copy()
    u = u[u["_id"].notna() & u["_id"].ne("") & u["_qty"].notna() & (u["_qty"] >= 0) & u["_date"].notna()].copy()
    location_col = "warehouse" if "warehouse" in s.columns and "warehouse" in u.columns else None
    s["_location"] = s[location_col].astype("string").fillna("").str.strip() if location_col else ""
    u["_location"] = u[location_col].astype("string").fillna("").str.strip() if location_col else ""
    unit_s = next((c for c in ("unit", "uom", "unit_of_measure") if c in s.columns), None)
    unit_u = next((c for c in ("unit", "uom", "unit_of_measure") if c in u.columns), None)
    reorder_col = next((c for c in ("reorder_point", "minimum_stock_level", "min_stock_level") if c in s.columns), None)
    target_col = next((c for c in ("target_stock_level", "maximum_stock_level", "max_stock_level") if c in s.columns), None)
    rows = []
    for _, item in s.iterrows():
        pid, loc = str(item["_id"]), str(item["_location"])
        matches = u[(u["_id"] == pid) & (u["_location"] == loc)]
        if pd.notna(item["_date"]):
            matches = matches[matches["_date"] <= item["_date"]]
        if matches.empty:
            metrics["insufficient_evidence"] += 1
            continue
        su = str(item.get(unit_s, "")).strip().casefold() if unit_s else ""
        uu = matches[unit_u].dropna().astype(str).str.strip().str.casefold().unique() if unit_u else []
        if (su and len(uu) and (len(uu) != 1 or uu[0] != su)) or (not su and len(uu) > 1):
            metrics["unit_conflicts"] += 1
            continue
        if unit_u and len(uu) > 1:
            metrics["unit_conflicts"] += 1
            continue
        if snap_col and pd.isna(item["_date"]):
            metrics["insufficient_evidence"] += 1
            continue
        first, last = matches["_date"].min(), matches["_date"].max()
        days = max(1, (last.normalize() - first.normalize()).days + 1)
        daily = float(matches["_qty"].sum()) / days
        lead = float(item["_lead"])
        ltd = daily * lead
        rp = pd.to_numeric(pd.Series([item.get(reorder_col)]), errors="coerce").iloc[0] if reorder_col else float("nan")
        target = pd.to_numeric(pd.Series([item.get(target_col)]), errors="coerce").iloc[0] if target_col else float("nan")
        valid_rp = pd.notna(rp) and float(rp) >= 0
        valid_target = pd.notna(target) and float(target) >= 0
        status = "Insufficient policy evidence"
        order_qty = None
        if valid_rp:
            status = "Reorder review" if float(item["_qty"]) <= float(rp) else "Above recorded reorder point"
            if status == "Reorder review" and valid_target and float(target) >= float(item["_qty"]):
                order_qty = round(float(target) - float(item["_qty"]), 4)
        if status == "Reorder review":
            metrics["reorder_candidates"] += 1
        if not valid_rp or (status == "Reorder review" and not valid_target):
            metrics["insufficient_evidence"] += 1
        rows.append({
            "product_id": pid, "product": str(item.get("product", item.get("item_name", ""))),
            "warehouse": loc, "unit": str(item.get(unit_s, "")) if unit_s else "",
            "stock_quantity": float(item["_qty"]), "average_daily_demand": round(daily, 4),
            "lead_time_days": lead, "lead_time_demand": round(ltd, 4),
            "recorded_reorder_point": float(rp) if valid_rp else None,
            "recorded_target_stock": float(target) if valid_target else None,
            "reorder_status": status, "suggested_order_quantity": order_qty,
            "evidence": "Lead-time demand is an observed-usage estimate. Reorder status and order quantity are shown only when explicit company reorder-point and target-stock values are recorded; no safety stock, MOQ, pack size or default threshold is assumed.",
        })
        metrics["products_reviewed"] += 1
    table = pd.DataFrame(rows, columns=columns)
    summary = (f"Reviewed {metrics['products_reviewed']} product/location records; "
               f"{metrics['reorder_candidates']} meet an explicitly recorded reorder point. "
               f"{metrics['insufficient_evidence']} lack required threshold/target evidence, "
               f"{metrics['unit_conflicts']} have incompatible units, and {metrics['invalid_records']} source rows contain invalid values. "
               "Lead-time demand is a planning estimate, not an automatically recommended order quantity.")
    return {"summary": summary, "table": table, "metrics": metrics}


def format_reorder_optimisation(result: dict) -> str:
    return str(result.get("summary") or "Reorder optimisation unavailable.")
