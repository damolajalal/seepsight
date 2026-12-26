"""Transparent procurement intelligence data-readiness scoring.

Scores source-data availability and joinability only. It is not a measure of
procurement performance, control effectiveness, or business maturity.
"""
from __future__ import annotations

import pandas as pd


SOURCE_SPECS = {
    "Purchase orders": {
        "tables": ("purchase_orders", "orders", "po"),
        "required": ("po_id", "purchase_order_id", "order_id"),
        "supporting": (("supplier_id", "supplier"), ("po_date", "order_date", "created_at"),
                       ("quantity", "ordered_quantity"), ("unit_price", "price", "amount")),
    },
    "Suppliers": {
        "tables": ("suppliers", "supplier_master", "vendors"),
        "required": ("supplier_id", "vendor_id"),
        "supporting": (("supplier_name", "name", "vendor_name"),),
    },
    "Receipts": {
        "tables": ("receipts", "goods_receipts", "grn", "receipt"),
        "required": ("receipt_id", "grn_id"),
        "supporting": (("po_id", "purchase_order_id", "order_id"),
                       ("receipt_date", "received_date"),
                       ("received_quantity", "quantity_received")),
    },
    "Invoices": {
        "tables": ("invoices", "ap_invoices", "invoice"),
        "required": ("invoice_id", "bill_id"),
        "supporting": (("supplier_id", "vendor_id"), ("invoice_date", "bill_date"),
                       ("amount", "invoice_amount", "total")),
    },
    "Contracts": {
        "tables": ("contracts", "supplier_contracts", "agreements", "contract"),
        "required": ("contract_id", "agreement_id"),
        "supporting": (("supplier_id", "vendor_id"), ("start_date", "effective_date"),
                       ("end_date", "expiry_date"), ("currency",),
                       ("unit_price", "contract_price", "price")),
    },
    "Approvals": {
        "tables": ("approvals", "purchase_approvals", "approval_logs"),
        "required": ("approval_id", "workflow_id"),
        "supporting": (("po_id", "purchase_order_id", "order_id"),
                       ("approver_id", "approved_by"), ("approval_status", "status")),
    },
    "Inventory and usage": {
        "tables": ("inventory", "stock", "inventory_transactions", "stock_issues", "usage", "consumption"),
        "required": ("product_id", "item_id", "sku"),
        "supporting": (("quantity", "stock_quantity", "issued_quantity"),
                       ("date", "transaction_date", "snapshot_date")),
    },
}


def assess_intelligence_readiness(tables: dict) -> dict:
    """Return transparent data-readiness coverage using only supplied DataFrames."""
    columns = ["source_area", "source_table", "records_available", "identifier_present",
               "supporting_fields_present", "supporting_fields_expected",
               "supporting_coverage_percent", "identifier_completeness_percent", "identifier_uniqueness_percent",
               "duplicate_identifier_count", "readiness_points", "maximum_points", "status", "limitations"]
    empty = pd.DataFrame(columns=columns)
    if not isinstance(tables, dict):
        return {"summary": "Readiness scoring requires a mapping of company source tables.",
                "table": empty, "metrics": {"readiness_score": None, "areas_available": 0,
                                             "areas_not_assessed": len(SOURCE_SPECS)}}
    rows = []
    for area, spec in SOURCE_SPECS.items():
        candidates = [(name, tables.get(name)) for name in spec["tables"]
                      if isinstance(tables.get(name), pd.DataFrame) and not tables[name].empty]
        if not candidates:
            rows.append({"source_area": area, "source_table": None, "records_available": 0,
                         "identifier_present": False, "supporting_fields_present": 0,
                         "supporting_fields_expected": len(spec["supporting"]),
                         "supporting_coverage_percent": None,
                         "identifier_completeness_percent": None, "identifier_uniqueness_percent": None,
                         "duplicate_identifier_count": 0, "readiness_points": 0,
                         "maximum_points": 100, "status": "Not assessed",
                         "limitations": "No populated source table supplied; missing data is not proof of process failure."})
            continue
        name, frame = max(candidates, key=lambda pair: len(pair[1].columns))
        normalized = {str(col).strip().casefold(): col for col in frame.columns}
        identifier = next((normalized[a.casefold()] for a in spec["required"] if a.casefold() in normalized), None)
        supporting = [next((normalized[a.casefold()] for a in group if a.casefold() in normalized), None)
                      for group in spec["supporting"]]
        present = [col for col in supporting if col is not None]
        coverage = len(present) / len(spec["supporting"]) if spec["supporting"] else 1.0
        identifiers = (
            frame[identifier].astype("string").str.strip()
            if identifier else pd.Series(pd.NA, index=frame.index, dtype="string")
        )
        valid_identifiers = identifiers.notna() & identifiers.ne("").fillna(False)
        id_completeness = float(valid_identifiers.mean()) if len(frame) else 0.0
        unique_count = int(identifiers[valid_identifiers].nunique()) if valid_identifiers.any() else 0
        valid_count = int(valid_identifiers.sum())
        uniqueness = unique_count / valid_count if valid_count else 0.0
        duplicate_count = max(0, valid_count - unique_count)
        # 40 points for source presence, 15 for populated identifiers,
        # 15 for non-duplicated identifiers, and 30 for supporting fields.
        points = round(40 + 15 * id_completeness + 15 * uniqueness + 30 * coverage, 1)
        status = "Ready for further validation" if points >= 85 else ("Partially ready" if points >= 60 else "Limited readiness")
        rows.append({"source_area": area, "source_table": name, "records_available": int(len(frame)),
                     "identifier_present": bool(identifier), "supporting_fields_present": len(present),
                     "supporting_fields_expected": len(spec["supporting"]),
                     "supporting_coverage_percent": round(coverage * 100, 1),
                     "identifier_completeness_percent": round(id_completeness * 100, 1),
                     "identifier_uniqueness_percent": round(uniqueness * 100, 1),
                     "duplicate_identifier_count": duplicate_count,
                     "readiness_points": points, "maximum_points": 100, "status": status,
                     "limitations": "Heuristic data availability, identifier completeness/uniqueness and supporting-field coverage only. Does not test accuracy, semantic correctness, cross-table join success, freshness, process performance or control effectiveness."})
    table = pd.DataFrame(rows, columns=columns)
    assessed = table[table["source_table"].notna()]
    score = round(float(assessed["readiness_points"].mean()), 1) if not assessed.empty else None
    not_assessed = int(len(SOURCE_SPECS) - len(assessed))
    summary = (
        f"Procurement intelligence data-readiness score: {score:.1f}/100 across "
        f"{len(assessed)} available source areas; {not_assessed} areas were not assessed."
        if score is not None else
        f"No populated source areas were available; all {len(SOURCE_SPECS)} areas remain not assessed."
    )
    summary += " The score is a transparent data-readiness heuristic, not a procurement maturity rating, audit result or guarantee that analyses will be reliable."
    return {"summary": summary, "table": table, "metrics": {
        "readiness_score": score, "areas_available": int(len(assessed)),
        "areas_not_assessed": not_assessed,
    }}


def format_intelligence_readiness(result: dict) -> str:
    """Render a concise, inspectable breakdown without hiding unassessed areas."""
    parts = [str(result.get("summary") or "Procurement intelligence readiness unavailable.")]
    table = result.get("table")
    if not isinstance(table, pd.DataFrame) or table.empty:
        return "\\n".join(parts)
    parts.append("Source-area breakdown:")
    for _, row in table.iterrows():
        area = str(row.get("source_area") or "Unknown source area")
        status = str(row.get("status") or "Not assessed")
        if status == "Not assessed":
            parts.append(f"- {area}: Not assessed; no populated source table was available.")
            continue
        parts.append(
            f"- {area}: {row.get('readiness_points', 0)}/100; {status}; "
            f"{row.get('records_available', 0)} records; "
            f"identifier completeness {row.get('identifier_completeness_percent', 0)}%; "
            f"identifier uniqueness {row.get('identifier_uniqueness_percent', 0)}%; "
            f"supporting fields {row.get('supporting_coverage_percent', 0)}%."
        )
        duplicates = int(row.get("duplicate_identifier_count", 0) or 0)
        if duplicates:
            parts.append(f"  Duplicate identifiers detected: {duplicates}; investigate before relying on joins.")
    parts.append(
        "Interpretation: the score describes the average readiness of populated source areas only. "
        "It does not score missing areas as failures and does not prove cross-table joins, data accuracy, "
        "control effectiveness or procurement performance."
    )
    return "\\n".join(parts)
