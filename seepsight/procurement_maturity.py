"""Evidence-coverage-based procurement maturity self-assessment.

This is a provisional internal evidence assessment, not an industry benchmark,
certification, audit opinion or judgement of operational effectiveness.
"""
from __future__ import annotations

import pandas as pd


DIMENSIONS = {
    "Purchase process visibility": {
        "tables": ("purchase_orders", "orders", "po"),
        "fields": (("po_id", "purchase_order_id", "order_id"), ("po_date", "order_date", "created_at"),
                   ("supplier_id", "supplier"), ("quantity", "ordered_quantity"),
                   ("unit_price", "price", "amount")),
    },
    "Supplier information": {
        "tables": ("suppliers", "supplier_master", "vendors"),
        "fields": (("supplier_id", "vendor_id"), ("supplier_name", "name", "vendor_name")),
    },
    "Goods receipt and quality evidence": {
        "tables": ("receipts", "goods_receipts", "grn", "receipt"),
        "fields": (("receipt_id", "grn_id"), ("po_id", "purchase_order_id", "order_id"),
                   ("receipt_date", "received_date"), ("received_quantity", "quantity_received")),
    },
    "Invoice and payment controls": {
        "tables": ("invoices", "ap_invoices", "payments", "invoice"),
        "fields": (("invoice_id", "bill_id"), ("supplier_id", "vendor_id"),
                   ("invoice_date", "bill_date"), ("amount", "invoice_amount", "total")),
    },
    "Contract and pricing governance": {
        "tables": ("contracts", "supplier_contracts", "agreements", "contract"),
        "fields": (("contract_id", "agreement_id"), ("supplier_id", "vendor_id"),
                   ("start_date", "effective_date"), ("end_date", "expiry_date"),
                   ("currency",), ("unit_price", "contract_price", "price")),
    },
    "Approval traceability": {
        "tables": ("approvals", "purchase_approvals", "approval_logs"),
        "fields": (("approval_id", "workflow_id"), ("po_id", "purchase_order_id", "order_id"),
                   ("approver_id", "approved_by"), ("approval_status", "status")),
    },
    "Inventory and demand visibility": {
        "tables": ("inventory", "stock", "inventory_transactions", "stock_issues", "usage", "consumption"),
        "fields": (("product_id", "item_id", "sku"), ("quantity", "stock_quantity", "issued_quantity"),
                   ("date", "transaction_date", "snapshot_date")),
    },
}


def assess_procurement_maturity(tables: dict) -> dict:
    """Assess available data coverage across procurement control dimensions."""
    columns = ["dimension", "evidence_table", "records_available", "fields_expected",
               "fields_observed", "field_coverage_percent", "evidence_status",
               "missing_fields", "interpretation"]
    empty = pd.DataFrame(columns=columns)
    if not isinstance(tables, dict):
        return {"summary": "Maturity assessment requires a mapping of company data tables.", "table": empty,
                "metrics": {"dimensions_assessed": 0, "dimensions_not_assessed": len(DIMENSIONS), "overall_coverage_percent": None}}
    rows = []
    assessed_weight = 0
    total_weight = 0
    for dimension, spec in DIMENSIONS.items():
        candidates = [(name, tables.get(name)) for name in spec["tables"]
                      if isinstance(tables.get(name), pd.DataFrame) and not tables[name].empty]
        if not candidates:
            rows.append({"dimension": dimension, "evidence_table": None, "records_available": 0,
                         "fields_expected": len(spec["fields"]), "fields_observed": 0,
                         "field_coverage_percent": None, "evidence_status": "Not assessed",
                         "missing_fields": "; ".join("/".join(group) for group in spec["fields"]),
                         "interpretation": "No populated source table was supplied; absence of data is not proof that the control is absent."})
            continue
        # Select the richest known table; do not silently merge unrelated sources.
        name, frame = max(candidates, key=lambda pair: len(set(map(str, pair[1].columns))))
        normalized = {str(col).strip().casefold() for col in frame.columns}
        observed = [group for group in spec["fields"] if any(alias.casefold() in normalized for alias in group)]
        coverage = len(observed) / len(spec["fields"]) * 100
        missing = [" / ".join(group) for group in spec["fields"] if group not in observed]
        if coverage >= 100:
            status = "Strong data coverage"
        elif coverage >= 60:
            status = "Partial data coverage"
        else:
            status = "Limited data coverage"
        rows.append({"dimension": dimension, "evidence_table": name,
                     "records_available": int(len(frame)), "fields_expected": len(spec["fields"]),
                     "fields_observed": len(observed), "field_coverage_percent": round(coverage, 1),
                     "evidence_status": status, "missing_fields": "; ".join(missing) or "None",
                     "interpretation": "Measures presence of expected data fields only; it does not verify control design, operation, approval compliance or data accuracy."})
        assessed_weight += len(observed)
        total_weight += len(spec["fields"])
    table = pd.DataFrame(rows, columns=columns)
    assessed = int(table["field_coverage_percent"].notna().sum())
    not_assessed = len(DIMENSIONS) - assessed
    overall = round(assessed_weight / total_weight * 100, 1) if total_weight else None
    summary = (
        f"Assessed {assessed} of {len(DIMENSIONS)} procurement dimensions from available company data; "
        f"{not_assessed} were not assessed. Expected-field coverage across all dimensions is "
        f"{overall:.1f}%." if overall is not None else
        f"No procurement dimensions could be assessed from the supplied data; {len(DIMENSIONS)} remain not assessed."
    )
    summary += " This is a provisional data-evidence maturity view, not an industry benchmark, certification, audit opinion or confirmation that controls operate effectively."
    return {"summary": summary, "table": table, "metrics": {
        "dimensions_assessed": assessed, "dimensions_not_assessed": not_assessed,
        "overall_coverage_percent": overall,
    }}


def format_procurement_maturity(result: dict) -> str:
    return str(result.get("summary") or "Procurement maturity assessment unavailable.")
