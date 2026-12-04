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
