"""Evidence-based duplicate-document controls for procurement source tables.

These helpers are deliberately separate from the order-ledger leak detectors:
invoice and purchase-order exports can contain multiple legitimate lines per
document. A duplicate is only raised when a stable document identifier and
supplier are present and the records are materially identical on the available
comparison fields. They return review candidates, not fraud conclusions.
"""
from __future__ import annotations

from typing import Iterable

import pandas as pd


def _normalise_text(series: pd.Series) -> pd.Series:
    return series.astype("string").str.strip().str.casefold()


def _duplicate_groups(
    frame: pd.DataFrame,
    keys: Iterable[str],
    evidence_columns: Iterable[str],
    document_label: str,
) -> pd.DataFrame:
    keys = list(keys)
    evidence_columns = [c for c in evidence_columns if c in frame.columns]
    required = [c for c in keys if c in frame.columns]
    if len(required) != len(keys) or frame.empty:
        return pd.DataFrame(columns=[
            "control", "document_id", "supplier", "record_count",
            "source_rows", "evidence",
        ])

    work = frame.copy()
    for column in keys:
        work[column] = _normalise_text(work[column])
    valid = work[keys].notna().all(axis=1)
    for column in keys:
        valid &= work[column].ne("")
    work = work.loc[valid].copy()
    if work.empty:
        return pd.DataFrame(columns=[
            "control", "document_id", "supplier", "record_count",
            "source_rows", "evidence",
        ])

    # Compare available material fields, not just the document number. This
    # avoids flagging multiple legitimate lines from the same document.
    compare = [c for c in evidence_columns if c not in keys]
    if compare:
        signatures = work[compare].astype("string").fillna("<missing>")
        work["_signature"] = pd.util.hash_pandas_object(signatures, index=False).astype("string")
        group_keys = keys + ["_signature"]
    else:
        # Without material fields, identifier repetition is only a candidate
        # and is labelled accordingly in the evidence.
        work["_signature"] = "identifier-only"
        group_keys = keys + ["_signature"]

    results = []
    for _, group in work.groupby(group_keys, dropna=False, sort=False):
        if len(group) < 2:
            continue
        first = group.iloc[0]
        doc_id = first[keys[0]]
        supplier = first[keys[1]] if len(keys) > 1 else ""
        row_numbers = [int(i) for i in group.index]
        detail = (
            "matching document identifier, supplier and available material fields"
            if compare else
            "repeated document identifier and supplier; material fields unavailable"
        )
        results.append({
            "control": document_label,
            "document_id": str(doc_id),
            "supplier": str(supplier),
            "record_count": int(len(group)),
            "source_rows": row_numbers,
            "evidence": detail,
        })
    return pd.DataFrame(results, columns=[
        "control", "document_id", "supplier", "record_count",
        "source_rows", "evidence",
    ])


def detect_duplicate_invoices(frame: pd.DataFrame) -> pd.DataFrame:
    """Find repeated supplier invoice documents with matching material details.

    Expected columns: invoice_id or invoice_number, supplier, and any available
    invoice_date, invoice_total/payment_amount, currency. Missing identifiers
    or supplier values result in no finding.
    """
    if "invoice_id" in frame.columns and frame["invoice_id"].notna().any():
        document_column = "invoice_id"
    elif "invoice_number" in frame.columns:
        document_column = "invoice_number"
    else:
        return pd.DataFrame(columns=[
            "control", "document_id", "supplier", "record_count",
            "source_rows", "evidence",
        ])
    amount_column = next(
        (c for c in ("invoice_total", "invoice_amount", "payment_amount") if c in frame.columns),
        None,
    )
    material = [c for c in ("invoice_date", amount_column, "currency") if c]
    return _duplicate_groups(
        frame, [document_column, "supplier"], material, "Duplicate invoice",
    )


def detect_duplicate_purchase_orders(frame: pd.DataFrame) -> pd.DataFrame:
    """Find repeated PO documents only when their available material details match.

    Multiple legitimate PO lines with different products, quantities or prices
    are not grouped as duplicates when those fields are present.
    """
    if "po_id" not in frame.columns:
        return pd.DataFrame(columns=[
            "control", "document_id", "supplier", "record_count",
            "source_rows", "evidence",
        ])
    material = [
        c for c in (
            "po_date", "po_total", "currency", "product_id", "product",
            "ordered_qty", "po_unit_price",
        ) if c in frame.columns
    ]
    return _duplicate_groups(
        frame, ["po_id", "supplier"], material, "Duplicate purchase order",
    )


def detect_contract_price_violations(frame: pd.DataFrame, tolerance: float = 0.0) -> pd.DataFrame:
    """Flag order unit prices above the matched contracted unit price.

    Requires both PO and contract unit prices. If contract validity dates and
    PO dates are supplied, only orders within the contract period are assessed.
    The result is a review candidate, not proof of overpayment.
    """
    required = {"po_unit_price", "contract_unit_price"}
    if not required.issubset(frame.columns) or frame.empty:
        return pd.DataFrame(columns=[
            "control", "source_row", "po_id", "supplier", "po_unit_price",
            "contract_unit_price", "difference_per_unit", "evidence",
        ])
    work = frame.copy()
    work["_po_price"] = pd.to_numeric(work["po_unit_price"], errors="coerce")
    work["_contract_price"] = pd.to_numeric(work["contract_unit_price"], errors="coerce")
    valid = work["_po_price"].notna() & work["_contract_price"].notna()
    valid &= work["_po_price"] >= 0
    valid &= work["_contract_price"] >= 0
    if "contract_start_date" in work.columns and "po_date" in work.columns:
        start = pd.to_datetime(work["contract_start_date"], errors="coerce")
        order_date = pd.to_datetime(work["po_date"], errors="coerce")
        valid &= start.isna() | order_date.isna() | (order_date >= start)
    if "contract_end_date" in work.columns and "po_date" in work.columns:
        end = pd.to_datetime(work["contract_end_date"], errors="coerce")
        order_date = pd.to_datetime(work["po_date"], errors="coerce")
        valid &= end.isna() | order_date.isna() | (order_date <= end)
    difference = work["_po_price"] - work["_contract_price"]
    valid &= difference > float(tolerance)
    rows = []
    for idx in work.index[valid]:
        row = work.loc[idx]
        rows.append({
            "control": "Contract price violation",
            "source_row": int(idx),
            "po_id": str(row.get("po_id", "")),
            "supplier": str(row.get("supplier", "")),
            "po_unit_price": float(row["_po_price"]),
            "contract_unit_price": float(row["_contract_price"]),
            "difference_per_unit": float(row["_po_price"] - row["_contract_price"]),
            "evidence": "PO unit price exceeds the supplied contract unit price; verify product, grade, unit, currency and contract applicability",
        })
    return pd.DataFrame(rows, columns=[
        "control", "source_row", "po_id", "supplier", "po_unit_price",
        "contract_unit_price", "difference_per_unit", "evidence",
    ])


def detect_unapproved_supplier_purchases(frame: pd.DataFrame) -> pd.DataFrame:
    """Flag orders linked to suppliers explicitly marked as not approved.

    Unknown or blank supplier statuses are not treated as proof of approval or
    disapproval; they are skipped pending supplier-master evidence.
    """
    required = {"supplier", "supplier_status"}
    columns = ["control", "source_row", "po_id", "supplier", "supplier_status", "evidence"]
    if not required.issubset(frame.columns) or frame.empty:
        return pd.DataFrame(columns=columns)
    status = frame["supplier_status"].astype("string").str.strip().str.casefold()
    not_approved = {
        "unapproved", "not approved", "inactive", "suspended", "blocked",
        "blacklisted", "rejected", "terminated", "disabled",
    }
    mask = status.isin(not_approved) & frame["supplier"].notna()
    rows = []
    for idx in frame.index[mask]:
        row = frame.loc[idx]
        rows.append({
            "control": "Purchase from unapproved supplier",
            "source_row": int(idx),
            "po_id": str(row.get("po_id", "")),
            "supplier": str(row["supplier"]),
            "supplier_status": str(row["supplier_status"]),
            "evidence": "Supplier master explicitly records a non-approved status; verify status effective date and purchase authorisation",
        })
    return pd.DataFrame(rows, columns=columns)


def detect_inventory_reorder_risks(frame: pd.DataFrame) -> pd.DataFrame:
    """Flag stock at/below its recorded reorder threshold; not a stockout prediction."""
    columns = ["control", "source_row", "product_id", "sku", "warehouse",
               "stock_on_hand", "reorder_level", "shortfall_to_reorder", "evidence"]
    required = {"stock_on_hand", "reorder_level"}
    if not required.issubset(frame.columns) or frame.empty:
        return pd.DataFrame(columns=columns)
    stock = pd.to_numeric(frame["stock_on_hand"], errors="coerce")
    threshold = pd.to_numeric(frame["reorder_level"], errors="coerce")
    mask = stock.notna() & threshold.notna() & (stock <= threshold) & (stock >= 0) & (threshold >= 0)
    rows = []
    for idx in frame.index[mask]:
        row = frame.loc[idx]
        rows.append({
            "control": "Inventory at or below reorder level",
            "source_row": int(idx),
            "product_id": str(row.get("product_id", "")),
            "sku": str(row.get("sku", "")),
            "warehouse": str(row.get("warehouse", "")),
            "stock_on_hand": float(stock.loc[idx]),
            "reorder_level": float(threshold.loc[idx]),
            "shortfall_to_reorder": float(max(0, threshold.loc[idx] - stock.loc[idx])),
            "evidence": "Recorded stock is at or below the supplied reorder threshold; verify snapshot date, reservations, lead time and demand before action",
        })
    return pd.DataFrame(rows, columns=columns)
