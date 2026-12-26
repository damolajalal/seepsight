"""Deterministic purchase consolidation scenario comparison."""
from __future__ import annotations

import pandas as pd


def simulate_purchase_consolidation(orders: pd.DataFrame) -> dict:
    """Compare explicit baseline and consolidated order lines by product/currency/unit."""
    metrics = {"rows_reviewed": 0, "products_compared": 0,
               "incomparable_products": 0, "invalid_rows": 0}
    columns = ["product_id", "currency", "unit", "baseline_order_count",
               "consolidated_order_count", "baseline_quantity",
               "consolidated_quantity", "baseline_estimated_total",
               "consolidated_estimated_total", "estimated_difference",
               "comparison_status", "limitations"]
    empty = pd.DataFrame(columns=columns)
    required = {"product_id", "scenario", "order_id", "quantity",
                "unit_price", "currency", "unit"}
    if not isinstance(orders, pd.DataFrame) or orders.empty:
        return {"summary": "Purchase consolidation requires explicit baseline and consolidated order lines.", "table": empty, "metrics": metrics}
    missing = required - set(orders.columns)
    if missing:
        return {"summary": "Purchase consolidation is inconclusive; missing fields: " + ", ".join(sorted(missing)) + ".", "table": empty, "metrics": metrics}
    frame = orders.copy()
    for col in ("product_id", "scenario", "order_id", "currency", "unit"):
        frame[f"_{col}"] = frame[col].astype("string").str.strip()
    frame["_quantity"] = pd.to_numeric(frame["quantity"], errors="coerce")
    frame["_price"] = pd.to_numeric(frame["unit_price"], errors="coerce")
    valid = (
        frame["_product_id"].notna() & frame["_product_id"].ne("") &
        frame["_scenario"].str.casefold().isin(["baseline", "consolidated"]) &
        frame["_order_id"].notna() & frame["_order_id"].ne("") &
        frame["_currency"].notna() & frame["_currency"].ne("") &
        frame["_unit"].notna() & frame["_unit"].ne("") &
        frame["_quantity"].notna() & (frame["_quantity"] > 0) &
        frame["_price"].notna() & (frame["_price"] >= 0)
    )
    metrics["invalid_rows"] = int((~valid).sum())
    frame = frame[valid].copy()
    metrics["rows_reviewed"] = int(len(frame))
    rows = []
    for product_id, group in frame.groupby("_product_id", sort=False):
        # Different units/currencies cannot be combined into a common comparison.
        combinations = group[["_currency", "_unit"]].drop_duplicates()
        if len(combinations) != 1:
            metrics["incomparable_products"] += 1
            continue
        baseline = group[group["_scenario"].str.casefold().eq("baseline")]
        consolidated = group[group["_scenario"].str.casefold().eq("consolidated")]
        if baseline.empty or consolidated.empty:
            metrics["incomparable_products"] += 1
            continue
        # Duplicate order IDs within a scenario are ambiguous; do not double-count.
        if baseline["_order_id"].str.casefold().duplicated().any() or consolidated["_order_id"].str.casefold().duplicated().any():
            metrics["incomparable_products"] += 1
            continue
        base_total = float((baseline["_quantity"] * baseline["_price"]).sum())
        consolidated_total = float((consolidated["_quantity"] * consolidated["_price"]).sum())
        base_qty = float(baseline["_quantity"].sum())
        consolidated_qty = float(consolidated["_quantity"].sum())
        rows.append({
            "product_id": str(product_id),
            "currency": str(combinations.iloc[0]["_currency"]),
            "unit": str(combinations.iloc[0]["_unit"]),
            "baseline_order_count": int(baseline["_order_id"].nunique()),
            "consolidated_order_count": int(consolidated["_order_id"].nunique()),
            "baseline_quantity": base_qty,
            "consolidated_quantity": consolidated_qty,
            "baseline_estimated_total": round(base_total, 4),
            "consolidated_estimated_total": round(consolidated_total, 4),
            "estimated_difference": round(consolidated_total - base_total, 4),
            "comparison_status": "Comparable scenario estimate",
            "limitations": "Uses only explicit order-line quantities and unit prices. No volume discount, freight, tax, MOQ, capacity, delivery, quality, contract or operational feasibility is assumed.",
        })
        metrics["products_compared"] += 1
    table = pd.DataFrame(rows, columns=columns)
    summary = (
        f"Reviewed {metrics['rows_reviewed']} valid order lines and compared "
        f"{metrics['products_compared']} product scenarios; "
        f"{metrics['incomparable_products']} product groups lacked a safe like-for-like comparison "
        f"and {metrics['invalid_rows']} rows were invalid. Differences are scenario estimates, "
        "not confirmed savings or proof that orders can operationally be consolidated."
    )
    return {"summary": summary, "table": table, "metrics": metrics}


def format_purchase_consolidation(result: dict) -> str:
    return str(result.get("summary") or "Purchase consolidation simulation unavailable.")
