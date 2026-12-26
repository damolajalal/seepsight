"""Evidence-led supplier switching comparison; no award or quality inference."""
from __future__ import annotations

import pandas as pd


def compare_supplier_switches(options: pd.DataFrame) -> dict:
    """Compare recorded alternatives against one explicit incumbent per product."""
    metrics = {"products_reviewed": 0, "alternatives_compared": 0,
               "incompatible_options": 0, "invalid_rows": 0,
               "missing_incumbents": 0}
    columns = ["product_id", "incumbent_supplier_id", "alternative_supplier_id",
               "currency", "unit", "incumbent_unit_price", "alternative_unit_price",
               "unit_price_difference", "quantity", "estimated_total_difference",
               "incumbent_lead_time_days", "alternative_lead_time_days",
               "comparison_status", "limitations"]
    empty = pd.DataFrame(columns=columns)
    required = {"product_id", "supplier_id", "current_supplier_id",
                "unit_price", "currency", "unit"}
    if not isinstance(options, pd.DataFrame) or options.empty:
        return {"summary": "Supplier switching analysis requires explicit incumbent and alternative supplier options.", "table": empty, "metrics": metrics}
    missing = required - set(options.columns)
    if missing:
        return {"summary": "Supplier switching analysis is inconclusive; missing required fields: " + ", ".join(sorted(missing)) + ".", "table": empty, "metrics": metrics}
    frame = options.copy()
    for col in ("product_id", "supplier_id", "current_supplier_id", "currency", "unit"):
        frame[f"_{col}"] = frame[col].astype("string").str.strip()
    frame["_price"] = pd.to_numeric(frame["unit_price"], errors="coerce")
    frame["_quantity"] = pd.to_numeric(frame["quantity"], errors="coerce") if "quantity" in frame else float("nan")
    frame["_lead"] = pd.to_numeric(frame["lead_time_days"], errors="coerce") if "lead_time_days" in frame else float("nan")
    valid = (
        frame["_product_id"].notna() & frame["_product_id"].ne("") &
        frame["_supplier_id"].notna() & frame["_supplier_id"].ne("") &
        frame["_current_supplier_id"].notna() & frame["_current_supplier_id"].ne("") &
        frame["_currency"].notna() & frame["_currency"].ne("") &
        frame["_unit"].notna() & frame["_unit"].ne("") &
        frame["_price"].notna() & (frame["_price"] > 0) &
        (frame["_quantity"].isna() | (frame["_quantity"] >= 0)) &
        (frame["_lead"].isna() | (frame["_lead"] >= 0))
    )
    metrics["invalid_rows"] = int((~valid).sum())
    frame = frame[valid].copy()
    rows = []
    for product_id, group in frame.groupby("_product_id", sort=False):
        incumbents = group[group["_supplier_id"].str.casefold() == group["_current_supplier_id"].str.casefold()]
        current_ids = group["_current_supplier_id"].str.casefold().unique()
        if len(current_ids) != 1 or len(incumbents) != 1:
            metrics["missing_incumbents"] += 1
            continue
        incumbent = incumbents.iloc[0]
        metrics["products_reviewed"] += 1
        seen = set()
        for _, alternative in group.iterrows():
            alt_id = str(alternative["_supplier_id"])
            if alt_id.casefold() == str(incumbent["_supplier_id"]).casefold():
                continue
            if alt_id.casefold() in seen:
                metrics["incompatible_options"] += 1
                continue
            seen.add(alt_id.casefold())
            compatible = (
                str(alternative["_currency"]).casefold() == str(incumbent["_currency"]).casefold()
                and str(alternative["_unit"]).casefold() == str(incumbent["_unit"]).casefold()
            )
            quantity = None
            if pd.notna(incumbent["_quantity"]) and pd.notna(alternative["_quantity"]):
                if float(incumbent["_quantity"]) == float(alternative["_quantity"]):
                    quantity = float(incumbent["_quantity"])
            if compatible:
                price_delta = round(float(alternative["_price"] - incumbent["_price"]), 4)
                total_delta = round(price_delta * quantity, 4) if quantity is not None else None
                status = "Comparable unit-price evidence"
                metrics["alternatives_compared"] += 1
            else:
                price_delta = total_delta = None
                status = "Not comparable: currency or unit differs"
                metrics["incompatible_options"] += 1
            rows.append({
                "product_id": str(product_id),
                "incumbent_supplier_id": str(incumbent["_supplier_id"]),
                "alternative_supplier_id": alt_id,
                "currency": str(alternative["_currency"]),
                "unit": str(alternative["_unit"]),
                "incumbent_unit_price": float(incumbent["_price"]) if compatible else None,
                "alternative_unit_price": float(alternative["_price"]) if compatible else None,
                "unit_price_difference": price_delta,
                "quantity": quantity,
                "estimated_total_difference": total_delta,
                "incumbent_lead_time_days": float(incumbent["_lead"]) if pd.notna(incumbent["_lead"]) else None,
                "alternative_lead_time_days": float(alternative["_lead"]) if pd.notna(alternative["_lead"]) else None,
                "comparison_status": status,
                "limitations": "Recorded price and lead-time comparison only. No FX/unit conversion, quality equivalence, capacity, delivery reliability, switching cost, contract penalty or supplier suitability is inferred. No supplier is selected or contacted.",
            })
    table = pd.DataFrame(rows, columns=columns)
    summary = (
        f"Reviewed {metrics['products_reviewed']} product incumbent records and compared "
        f"{metrics['alternatives_compared']} alternatives on compatible unit-price evidence. "
        f"{metrics['incompatible_options']} options were incompatible or ambiguous, "
        f"{metrics['missing_incumbents']} product groups lacked one unique incumbent, "
        f"and {metrics['invalid_rows']} rows were invalid. "
        "A lower recorded price alone does not establish that switching is beneficial."
    )
    return {"summary": summary, "table": table, "metrics": metrics}


def format_supplier_switches(result: dict) -> str:
    return str(result.get("summary") or "Supplier switching comparison unavailable.")
