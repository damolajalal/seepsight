"""Deterministic price-increase impact estimates from explicit company inputs."""
from __future__ import annotations

import pandas as pd


def analyse_price_increase_impact(changes: pd.DataFrame) -> dict:
    """Calculate scenario impact only where baseline/new price and quantity align."""
    metrics = {"rows_reviewed": 0, "comparable_rows": 0, "invalid_rows": 0,
               "incompatible_rows": 0, "total_estimated_increase": None,
               "currencies": []}
    columns = ["product_id", "supplier_id", "currency", "unit", "quantity",
               "current_unit_price", "proposed_unit_price", "unit_price_change",
               "increase_percent", "estimated_current_total",
               "estimated_proposed_total", "estimated_total_increase",
               "effective_date", "comparison_status"]
    empty = pd.DataFrame(columns=columns)
    required = {"product_id", "quantity", "current_unit_price",
                "proposed_unit_price", "currency", "unit"}
    if not isinstance(changes, pd.DataFrame) or changes.empty:
        return {"summary": "Price impact analysis requires explicit current and proposed prices and quantities.", "table": empty, "metrics": metrics}
    missing = required - set(changes.columns)
    if missing:
        return {"summary": "Price impact analysis is inconclusive; missing required fields: " + ", ".join(sorted(missing)) + ".", "table": empty, "metrics": metrics}
    frame = changes.copy()
    for col in ("product_id", "currency", "unit"):
        frame[f"_{col}"] = frame[col].astype("string").str.strip()
    frame["_quantity"] = pd.to_numeric(frame["quantity"], errors="coerce")
    frame["_current"] = pd.to_numeric(frame["current_unit_price"], errors="coerce")
    frame["_proposed"] = pd.to_numeric(frame["proposed_unit_price"], errors="coerce")
    valid = (
        frame["_product_id"].notna() & frame["_product_id"].ne("") &
        frame["_currency"].notna() & frame["_currency"].ne("") &
        frame["_unit"].notna() & frame["_unit"].ne("") &
        frame["_quantity"].notna() & (frame["_quantity"] > 0) &
        frame["_current"].notna() & (frame["_current"] > 0) &
        frame["_proposed"].notna() & (frame["_proposed"] >= 0)
    )
    metrics["invalid_rows"] = int((~valid).sum())
    frame = frame[valid].copy()
    metrics["rows_reviewed"] = int(len(frame))
    rows = []
    currencies = set()
    for _, item in frame.iterrows():
        currency = str(item["_currency"])
        currencies.add(currency)
        quantity = float(item["_quantity"])
        current = float(item["_current"])
        proposed = float(item["_proposed"])
        current_total = round(quantity * current, 4)
        proposed_total = round(quantity * proposed, 4)
        increase = round(proposed_total - current_total, 4)
        pct = round((proposed - current) / current * 100, 4)
        rows.append({
            "product_id": str(item["_product_id"]),
            "supplier_id": str(item.get("supplier_id", "")).strip() or None,
            "currency": currency, "unit": str(item["_unit"]),
            "quantity": quantity, "current_unit_price": current,
            "proposed_unit_price": proposed,
            "unit_price_change": round(proposed - current, 4),
            "increase_percent": pct,
            "estimated_current_total": current_total,
            "estimated_proposed_total": proposed_total,
            "estimated_total_increase": increase,
            "effective_date": str(item.get("effective_date", "")).strip() or None,
            "comparison_status": "Comparable estimate",
        })
        metrics["comparable_rows"] += 1
    table = pd.DataFrame(rows, columns=columns)
    metrics["currencies"] = sorted(currencies)
    # Never sum different currencies into one headline total.
    totals = {}
    if not table.empty:
        totals = {currency: round(float(group["estimated_total_increase"].sum()), 4)
                  for currency, group in table.groupby("currency")}
    metrics["total_estimated_increase"] = totals or None
    if len(currencies) > 1:
        summary_total = "Totals are separated by currency; no FX conversion was applied."
        metrics["incompatible_rows"] = len(table)
    elif currencies:
        currency = next(iter(currencies))
        summary_total = f"Estimated aggregate change: {currency} {totals[currency]:,.4f}."
    else:
        summary_total = "No comparable price rows."
    summary = (
        f"Reviewed {metrics['rows_reviewed']} valid price-change rows; "
        f"{metrics['comparable_rows']} were calculated from explicit quantities and prices. "
        f"{summary_total} These are scenario estimates, not confirmed future spend, supplier commitments or realised loss."
    )
    return {"summary": summary, "table": table, "metrics": metrics}


def format_price_increase_impact(result: dict) -> str:
    return str(result.get("summary") or "Price increase impact analysis unavailable.")
