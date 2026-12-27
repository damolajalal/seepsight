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


_SETTLED_PAYMENT_STATUSES = {
    "paid", "partially paid", "partially_paid", "settled", "cleared",
    "completed", "complete", "successful", "success", "processed", "posted",
}


def _confirmed_payment_rows(frame: pd.DataFrame) -> pd.DataFrame:
    """Keep only confirmed payments when a status field is supplied.

    Without a status field, retain legacy behaviour but callers must treat the
    result as a source-ledger reconciliation, not proof of bank settlement.
    """
    if "payment_status" not in frame.columns:
        return frame.copy()
    status = _normalise_text(frame["payment_status"])
    return frame.loc[status.isin(_SETTLED_PAYMENT_STATUSES)].copy()


def _payment_invoice_context_columns(payments: pd.DataFrame, invoices: pd.DataFrame):
    """Return comparable supplier/currency keys, or None when context mismatches."""
    columns = []
    payment_columns, invoice_columns = set(payments.columns), set(invoices.columns)
    supplier_fields = {"supplier_id", "supplier"}
    p_supplier, i_supplier = payment_columns & supplier_fields, invoice_columns & supplier_fields
    if "supplier_id" in p_supplier and "supplier_id" in i_supplier:
        columns.append("supplier_id")
    elif "supplier" in p_supplier and "supplier" in i_supplier:
        columns.append("supplier")
    elif p_supplier or i_supplier:
        return None
    if ("currency" in payment_columns) != ("currency" in invoice_columns):
        return None
    if "currency" in payment_columns:
        columns.append("currency")
    return columns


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
    if not ({"invoice_id", "invoice_number"} & set(frame.columns)):
        return pd.DataFrame(columns=[
            "control", "document_id", "supplier", "record_count",
            "source_rows", "evidence",
        ])
    work = frame.copy()
    # Prefer the stable invoice ID, but fall back row-by-row to the document
    # number when an export contains both columns and the ID is blank.
    identifiers = pd.Series(pd.NA, index=work.index, dtype="string")
    for column in ("invoice_id", "invoice_number"):
        if column in work.columns:
            candidate = work[column].astype("string").str.strip()
            identifiers = identifiers.fillna(candidate.where(candidate.ne("")))
    work["_invoice_document_key"] = identifiers
    amount_column = next(
        (c for c in ("invoice_total", "invoice_amount") if c in work.columns),
        None,
    )
    # Invoice exports often repeat document totals on every line. Include line
    # identity/quantity/rate so distinct legitimate lines are not mistaken for
    # duplicate copies of the same invoice.
    material = [
        c for c in (
            "invoice_date", amount_column, "currency", "po_id",
            "product_id", "product", "invoice_qty", "invoice_unit_price",
        ) if c
    ]
    return _duplicate_groups(
        work, ["_invoice_document_key", "supplier"], material, "Duplicate invoice",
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
            "contract_unit_price", "difference_per_unit", "quantity",
            "currency", "unit_of_measure", "potential_overcharge", "evidence",
        ])
    work = frame.copy()
    work["_po_price"] = pd.to_numeric(work["po_unit_price"], errors="coerce")
    work["_contract_price"] = pd.to_numeric(work["contract_unit_price"], errors="coerce")
    valid = work["_po_price"].notna() & work["_contract_price"].notna()
    valid &= work["_po_price"] >= 0
    valid &= work["_contract_price"] >= 0
    if "contract_start_date" in work.columns or "contract_end_date" in work.columns:
        if "po_date" not in work.columns:
            valid &= False
        else:
            order_date = pd.to_datetime(work["po_date"], errors="coerce")
            has_date_bound = pd.Series(False, index=work.index)
            in_period = pd.Series(True, index=work.index)
            if "contract_start_date" in work.columns:
                start = pd.to_datetime(work["contract_start_date"], errors="coerce")
                has_date_bound |= start.notna()
                in_period &= start.isna() | (order_date >= start)
            if "contract_end_date" in work.columns:
                end = pd.to_datetime(work["contract_end_date"], errors="coerce")
                has_date_bound |= end.notna()
                in_period &= end.isna() | (order_date <= end)
            # If either boundary exists, a missing PO date cannot be assumed
            # to fall within the contract's effective period.
            valid &= ~has_date_bound | (order_date.notna() & in_period)
    difference = work["_po_price"] - work["_contract_price"]
    valid &= difference > float(tolerance)
    quantity = (
        pd.to_numeric(work["ordered_qty"], errors="coerce")
        if "ordered_qty" in work.columns else pd.Series(float("nan"), index=work.index)
    )
    valid_quantity = quantity.notna() & (quantity > 0)
    if "currency" in work.columns:
        currency_available = work["currency"].astype("string").str.strip().ne("").fillna(False)
    else:
        currency_available = pd.Series(False, index=work.index)
    if "unit_of_measure" in work.columns:
        unit_available = work["unit_of_measure"].astype("string").str.strip().ne("").fillna(False)
    else:
        unit_available = pd.Series(False, index=work.index)
    # A price difference becomes a monetary estimate only with a positive
    # quantity and explicit currency/unit context.
    valid_amount = valid_quantity & currency_available & unit_available
    potential_overcharge = (difference * quantity).where(valid_amount)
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
            "quantity": float(quantity.loc[idx]) if valid_amount.loc[idx] else float("nan"),
            "currency": str(row.get("currency", "")).strip().upper(),
            "unit_of_measure": str(row.get("unit_of_measure", "")).strip(),
            "potential_overcharge": float(potential_overcharge.loc[idx]) if pd.notna(potential_overcharge.loc[idx]) else float("nan"),
            "evidence": (
                "PO unit price exceeds the matched contract rate; this is a potential price variance, not confirmed loss or recoverable cash. "
                "Verify product, grade, unit, currency, contract applicability, receipt quantity, invoices and payments."
            ),
        })
    return pd.DataFrame(rows, columns=[
        "control", "source_row", "po_id", "supplier", "po_unit_price",
        "contract_unit_price", "difference_per_unit", "quantity",
        "currency", "unit_of_measure", "potential_overcharge", "evidence",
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
    """Flag stock at/below its threshold only for rows with a valid snapshot date."""
    columns = ["control", "source_row", "product_id", "sku", "warehouse",
               "stock_on_hand", "reorder_level", "as_of_date",
               "shortfall_to_reorder", "evidence"]
    required = {"stock_on_hand", "reorder_level", "as_of_date"}
    if not required.issubset(frame.columns) or frame.empty:
        return pd.DataFrame(columns=columns)
    stock = pd.to_numeric(frame["stock_on_hand"], errors="coerce")
    threshold = pd.to_numeric(frame["reorder_level"], errors="coerce")
    snapshot_date = pd.to_datetime(frame["as_of_date"], errors="coerce")
    mask = (
        stock.notna() & threshold.notna() & snapshot_date.notna()
        & (stock <= threshold) & (stock >= 0) & (threshold >= 0)
    )
    rows = []
    for idx in frame.index[mask]:
        row = frame.loc[idx]
        rows.append({
            "control": "Inventory at or below reorder level",
            "source_row": int(idx) if str(idx).lstrip("-").isdigit() else str(idx),
            "product_id": str(row.get("product_id", "")),
            "sku": str(row.get("sku", "")),
            "warehouse": str(row.get("warehouse", "")),
            "stock_on_hand": float(stock.loc[idx]),
            "reorder_level": float(threshold.loc[idx]),
            "as_of_date": snapshot_date.loc[idx].date(),
            "shortfall_to_reorder": float(max(0, threshold.loc[idx] - stock.loc[idx])),
            "evidence": "Recorded stock is at or below the supplied reorder threshold as of the stated snapshot date; verify snapshot freshness, reservations, lead time and demand before action",
        })
    return pd.DataFrame(rows, columns=columns)


def detect_duplicate_payments(frame: pd.DataFrame) -> pd.DataFrame:
    """Flag repeated payment references within supplier/currency context.

    Amount is not part of the grouping key: a reused bank reference with a
    different amount is still a duplicate-reference candidate.
    """
    columns = ["control", "source_rows", "payment_reference", "supplier_id",
               "currency", "payment_amount", "record_count", "evidence"]
    if not ({"payment_reference", "payment_id"} & set(frame.columns)) or frame.empty:
        return pd.DataFrame(columns=columns)
    work = frame.copy()
    reference = pd.Series(pd.NA, index=work.index, dtype="string")
    for column in ("payment_reference", "payment_id"):
        if column in work.columns:
            candidate = work[column].astype("string").str.strip()
            reference = reference.fillna(candidate.where(candidate.ne("")))
    work["_reference"] = reference.str.casefold()
    work = work[work["_reference"].notna() & work["_reference"].ne("")]
    if "payment_status" in work.columns:
        status = _normalise_text(work["payment_status"])
        excluded = {"void", "voided", "reversed", "failed", "cancelled", "canceled", "rejected"}
        work = work[~status.isin(excluded)]
    context = []
    for col, normalized in (("supplier_id", "_supplier_key"), ("currency", "_currency_key")):
        if col in work.columns:
            work[normalized] = _normalise_text(work[col])
            context.append(normalized)
    groups = work.groupby(["_reference"] + context, dropna=False, sort=False)
    rows = []
    for _, group in groups:
        if len(group) < 2:
            continue
        amounts = pd.to_numeric(group.get("payment_amount", pd.Series(index=group.index, dtype=float)), errors="coerce")
        distinct_amounts = amounts.dropna().round(2).nunique()
        first_amount = amounts.dropna()
        rows.append({
            "control": "Duplicate payment reference",
            "source_rows": [int(i) for i in group.index if str(i).lstrip("-").isdigit()],
            "payment_reference": str(group["_reference"].iloc[0]),
            "supplier_id": str(group["supplier_id"].iloc[0]) if "supplier_id" in group else "",
            "currency": str(group["currency"].iloc[0]) if "currency" in group else "",
            "payment_amount": float(first_amount.iloc[0]) if not first_amount.empty else None,
            "record_count": int(len(group)),
            "evidence": "The same payment reference and available supplier/currency context occur in multiple active source rows"
                + (" with differing amounts" if distinct_amounts > 1 else "")
                + "; verify bank records and transaction status before treating as a duplicate",
        })
    return pd.DataFrame(rows, columns=columns)


def detect_invoice_payment_overages(payments: pd.DataFrame, invoices: pd.DataFrame,
                                     tolerance: float = 0.0) -> pd.DataFrame:
    """Compare valid aggregated payments with invoice totals; partial payments are summed."""
    columns = ["control", "invoice_id", "supplier_id", "currency", "invoice_amount",
               "paid_amount", "overpayment_amount", "evidence"]
    required_p = {"invoice_id", "payment_amount"}
    required_i = {"invoice_id", "invoice_amount"}
    if payments.empty or invoices.empty or not required_p.issubset(payments.columns) or not required_i.issubset(invoices.columns):
        return pd.DataFrame(columns=columns)

    p = payments.copy()
    i = invoices.copy()
    # Normalize reconciliation keys consistently so case/whitespace differences
    # do not silently break a legitimate payment-to-invoice match.
    p["_invoice_key"] = p["invoice_id"].astype("string").str.strip().str.casefold()
    i["_invoice_key"] = i["invoice_id"].astype("string").str.strip().str.casefold()
    p["_paid"] = pd.to_numeric(p["payment_amount"], errors="coerce")
    i["_invoice_total"] = pd.to_numeric(i["invoice_amount"], errors="coerce")

    p = _confirmed_payment_rows(p)

    p = p[
        p["_invoice_key"].notna() & p["_invoice_key"].ne("")
        & p["_paid"].notna() & (p["_paid"] >= 0)
    ].copy()
    i = i[
        i["_invoice_key"].notna() & i["_invoice_key"].ne("")
        & i["_invoice_total"].notna() & (i["_invoice_total"] >= 0)
    ].copy()

    keys = ["_invoice_key"]
    context_columns = _payment_invoice_context_columns(p, i)
    if context_columns is None:
        return pd.DataFrame(columns=columns)
    for col in context_columns:
        key = f"_{col}_key"
        p[key] = _normalise_text(p[col])
        i[key] = _normalise_text(i[col])
        p = p[p[key].notna() & p[key].ne("")]
        i = i[i[key].notna() & i[key].ne("")]
        keys.append(key)

    paid = p.groupby(keys, dropna=False)["_paid"].sum().reset_index(name="paid_amount")
    # Keep display values tied to the exact normalized reconciliation key.
    display_columns = []
    supplier_display_column = (
        "supplier_id" if "supplier_id" in i.columns
        else "supplier" if "supplier" in i.columns
        else None
    )
    if supplier_display_column:
        i["_supplier_display"] = i[supplier_display_column]
        display_columns.append("_supplier_display")
    if "currency" in i.columns:
        i["_currency_display"] = i["currency"]
        display_columns.append("_currency_display")
    # Do not collapse multiple invoice records with the same reconciliation key.
    inv = i[keys + ["_invoice_total", "invoice_id"] + display_columns].drop_duplicates()
    if inv.duplicated(keys).any():
        return pd.DataFrame(columns=columns)

    joined = inv.merge(paid, on=keys, how="inner")
    rows = []
    for row in joined.itertuples(index=False):
        values = dict(zip(joined.columns, row))
        difference = float(values["paid_amount"] - values["_invoice_total"])
        if difference > tolerance:
            rows.append({
                "control": "Payments exceed invoice amount",
                "invoice_id": str(values["invoice_id"]),
                "supplier_id": str(values.get("_supplier_display", "")),
                "currency": str(values.get("_currency_display", "")),
                "invoice_amount": float(values["_invoice_total"]),
                "paid_amount": float(values["paid_amount"]),
                "overpayment_amount": difference,
                "evidence": "Aggregated non-void payment records exceed the matched invoice total; identifiers were normalized for case and whitespace. Confirm credit notes, refunds, withholding and currency before recovery action",
            })
    return pd.DataFrame(rows, columns=columns)



def detect_payments_without_matching_purchase_order(
    payments: pd.DataFrame, orders: pd.DataFrame
) -> pd.DataFrame:
    """Flag confirmed payment records without a comparable purchase-order match.

    Requires a PO register. Supplier and currency are included in the match
    when supplied by both ledgers; if present on only one side, matching is
    withheld rather than creating a false unmatched-payment result.
    """
    columns = [
        "control", "source_row", "payment_id", "payment_reference",
        "po_id", "supplier_id", "currency", "payment_amount", "evidence",
    ]
    if payments.empty or orders.empty or "po_id" not in payments.columns or "po_id" not in orders.columns:
        return pd.DataFrame(columns=columns)

    p = _confirmed_payment_rows(payments)
    o = orders.copy()
    context = []
    p_cols, o_cols = set(p.columns), set(o.columns)
    supplier_fields = {"supplier_id", "supplier"}
    p_supplier, o_supplier = p_cols & supplier_fields, o_cols & supplier_fields
    if "supplier_id" in p_supplier and "supplier_id" in o_supplier:
        context.append("supplier_id")
    elif "supplier" in p_supplier and "supplier" in o_supplier:
        context.append("supplier")
    elif p_supplier or o_supplier:
        return pd.DataFrame(columns=columns)
    if ("currency" in p_cols) != ("currency" in o_cols):
        return pd.DataFrame(columns=columns)
    if "currency" in p_cols:
        context.append("currency")

    def normalised(series):
        return series.astype("string").str.strip().str.casefold()

    keys = ["po_id"] + context
    p_keys, o_keys = [], []
    for column in keys:
        key = f"_{column}_key"
        p[key] = normalised(p[column])
        o[key] = normalised(o[column])
        p_keys.append(key)
        o_keys.append(key)
    valid_orders = o[o_keys].notna().all(axis=1)
    for key in o_keys:
        valid_orders &= o[key].ne("")
    known = set(map(tuple, o.loc[valid_orders, o_keys].drop_duplicates().itertuples(index=False, name=None)))

    rows = []
    for idx, row in p.iterrows():
        values = [row.get(key) for key in p_keys]
        missing = any(pd.isna(value) or not str(value).strip() for value in values)
        unmatched = missing or tuple(values) not in known
        if not unmatched:
            continue
        rows.append({
            "control": "Payment without matching purchase order",
            "source_row": int(idx) if str(idx).lstrip("-").isdigit() else str(idx),
            "payment_id": str(row.get("payment_id", "")),
            "payment_reference": str(row.get("payment_reference", row.get("bank_reference", ""))),
            "po_id": str(row.get("po_id", "")),
            "supplier_id": str(row.get("supplier_id", row.get("supplier", ""))),
            "currency": str(row.get("currency", "")),
            "payment_amount": pd.to_numeric(pd.Series([row.get("payment_amount")]), errors="coerce").iloc[0],
            "evidence": "Confirmed payment record has no PO identifier or no PO matches its normalized identifier and available supplier/currency context. Verify ledger completeness and payment authorization before escalation.",
        })
    return pd.DataFrame(rows, columns=columns)


def detect_payments_without_matching_invoice(payments: pd.DataFrame,
                                             invoices: pd.DataFrame) -> pd.DataFrame:
    """Flag active payments with no matching invoice in comparable context.

    If supplier or currency is supplied by only one side, matching is skipped
    rather than treating a same-number invoice from another context as a match.
    """
    columns = ["control", "source_row", "payment_id", "payment_reference",
               "invoice_id", "supplier_id", "currency", "payment_amount", "evidence"]
    if payments.empty or invoices.empty or "invoice_id" not in payments.columns or "invoice_id" not in invoices.columns:
        return pd.DataFrame(columns=columns)

    p = payments.copy()
    i = invoices.copy()
    p = _confirmed_payment_rows(p)

    context_keys = []
    context_columns = _payment_invoice_context_columns(p, i)
    if context_columns is None:
        return pd.DataFrame(columns=columns)
    for column in context_columns:
        key = f"_{column}_key"
        p[key] = _normalise_text(p[column])
        i[key] = _normalise_text(i[column])
        context_keys.append(key)

    p["_invoice_key"] = _normalise_text(p["invoice_id"])
    i["_invoice_key"] = _normalise_text(i["invoice_id"])
    match_keys = ["_invoice_key"] + context_keys
    valid_invoices = i[match_keys].dropna()
    for key in match_keys:
        valid_invoices = valid_invoices[valid_invoices[key].ne("")]
    valid_keys = set(map(tuple, valid_invoices.drop_duplicates().itertuples(index=False, name=None)))

    rows = []
    for idx, row in p.iterrows():
        values = [row.get(key) for key in match_keys]
        unmatched = any(pd.isna(value) or str(value).strip() == "" for value in values)
        if not unmatched:
            unmatched = tuple(values) not in valid_keys
        if not unmatched:
            continue
        rows.append({
            "control": "Payment without matching invoice",
            "source_row": int(idx) if str(idx).lstrip("-").isdigit() else str(idx),
            "payment_id": str(row.get("payment_id", "")),
            "payment_reference": str(row.get("payment_reference", row.get("bank_reference", ""))),
            "invoice_id": str(row.get("invoice_id", "")),
            "supplier_id": str(row.get("supplier_id", "")),
            "currency": str(row.get("currency", "")),
            "payment_amount": pd.to_numeric(pd.Series([row.get("payment_amount")]), errors="coerce").iloc[0],
            "evidence": "Payment record has no invoice identifier or no invoice matches its normalized invoice identifier and available supplier/currency context. Verify source coverage and matching records before treating as an unsupported payment",
        })
    return pd.DataFrame(rows, columns=columns)



def calculate_negotiated_savings(frame: pd.DataFrame) -> pd.DataFrame:
    """Estimate savings/leakage only from explicit, like-for-like negotiated baselines.

    Input rows must already represent an unambiguous contract-to-PO match.
    Required context: contract, supplier, product, currency and unit; an
    explicit pre-negotiation baseline, approved negotiated rate and PO quantity.
    Results are committed estimates, never realised cash savings.
    """
    columns = [
        "contract_id", "po_id", "supplier", "product", "currency",
        "unit_of_measure", "quantity", "baseline_unit_price",
        "negotiated_unit_price", "actual_unit_price",
        "estimated_negotiated_savings", "estimated_savings_leakage",
        "savings_status", "evidence",
    ]
    required = {
        "contract_id", "supplier", "product_id", "currency",
        "unit_of_measure", "baseline_unit_price", "contract_unit_price",
        "ordered_qty",
    }
    if frame.empty or not required.issubset(frame.columns):
        return pd.DataFrame(columns=columns)

    work = frame.copy()
    for field in ("baseline_unit_price", "contract_unit_price", "ordered_qty"):
        work[field] = pd.to_numeric(work[field], errors="coerce")
    actual_field = "po_unit_price" if "po_unit_price" in work.columns else None
    if actual_field:
        work[actual_field] = pd.to_numeric(work[actual_field], errors="coerce")

    for field in ("contract_id", "supplier", "product_id", "currency", "unit_of_measure"):
        work[field] = work[field].astype("string").str.strip()

    rows = []
    for _, row in work.iterrows():
        context = [row.get(field) for field in (
            "contract_id", "supplier", "product_id", "currency", "unit_of_measure"
        )]
        if any(pd.isna(value) or not str(value).strip() for value in context):
            continue
        baseline = row["baseline_unit_price"]
        negotiated = row["contract_unit_price"]
        quantity = row["ordered_qty"]
        if (pd.isna(baseline) or pd.isna(negotiated) or pd.isna(quantity)
                or baseline < 0 or negotiated < 0 or quantity <= 0
                or baseline <= negotiated):
            continue

        order_date = pd.to_datetime(row.get("po_date"), errors="coerce")
        start = pd.to_datetime(row.get("contract_start_date"), errors="coerce")
        end = pd.to_datetime(row.get("contract_end_date"), errors="coerce")
        if (pd.notna(start) or pd.notna(end)) and pd.isna(order_date):
            continue
        if pd.notna(start) and order_date < start:
            continue
        if pd.notna(end) and order_date > end:
            continue

        actual = row.get(actual_field) if actual_field else float("nan")
        leakage = (
            max(0.0, float(actual - negotiated) * float(quantity))
            if pd.notna(actual) and actual >= 0 else float("nan")
        )
        estimated = float((baseline - negotiated) * quantity)
        po_id = row.get("po_id", "")
        rows.append({
            "contract_id": str(row["contract_id"]),
            "po_id": str(po_id) if pd.notna(po_id) else "",
            "supplier": str(row["supplier"]),
            "product": str(row["product_id"]),
            "currency": str(row["currency"]).upper(),
            "unit_of_measure": str(row["unit_of_measure"]),
            "quantity": float(quantity),
            "baseline_unit_price": float(baseline),
            "negotiated_unit_price": float(negotiated),
            "actual_unit_price": float(actual) if pd.notna(actual) else float("nan"),
            "estimated_negotiated_savings": estimated,
            "estimated_savings_leakage": leakage,
            "savings_status": "committed estimate; settlement not verified",
            "evidence": (
                f"Baseline {baseline:g} and negotiated rate {negotiated:g} "
                f"{str(row['currency']).upper()} per {row['unit_of_measure']} "
                f"for quantity {quantity:g}; estimated negotiated savings "
                f"{estimated:g}. This is a PO-based estimate, not realised cash savings."
                + (f" Actual PO rate {actual:g} indicates potential price leakage of "
                   f"{leakage:g}." if pd.notna(actual) else
                   " Actual PO unit price is unavailable; leakage cannot be assessed.")
            ),
        })
    return pd.DataFrame(rows, columns=columns)

def detect_purchases_against_expired_contracts(frame: pd.DataFrame) -> pd.DataFrame:
    """Flag POs dated after an explicitly recorded contract expiry date.

    Requires a matched contract identifier, PO date and contract end date.
    Missing dates/IDs are skipped. This is a review candidate, not proof that
    the purchase was unauthorised; extensions and amendments must be checked.
    """
    columns = ["control", "source_row", "po_id", "contract_id", "supplier",
               "po_date", "contract_end_date", "evidence"]
    required = {"contract_id", "po_date", "contract_end_date"}
    if frame.empty or not required.issubset(frame.columns):
        return pd.DataFrame(columns=columns)
    work = frame.copy()
    po_date = pd.to_datetime(work["po_date"], errors="coerce")
    end_date = pd.to_datetime(work["contract_end_date"], errors="coerce")
    contract_id = work["contract_id"].astype("string").str.strip()
    valid = contract_id.notna() & contract_id.ne("") & po_date.notna() & end_date.notna()
    expired = valid & (po_date.dt.normalize() > end_date.dt.normalize())
    rows = []
    for idx in work.index[expired]:
        row = work.loc[idx]
        rows.append({
            "control": "Purchase against expired contract",
            "source_row": int(idx) if str(idx).lstrip("-").isdigit() else str(idx),
            "po_id": str(row.get("po_id", "")),
            "contract_id": str(row["contract_id"]),
            "supplier": str(row.get("supplier", "")),
            "po_date": po_date.loc[idx],
            "contract_end_date": end_date.loc[idx],
            "evidence": "Purchase-order date is later than the matched contract expiry date; verify approved extensions, amendments, grace periods and contract scope before escalation",
        })
    return pd.DataFrame(rows, columns=columns)


def detect_repeated_supplier_returns(frame: pd.DataFrame) -> pd.DataFrame:
    """Flag suppliers with at least two distinct recorded return/dispute IDs.

    This is a repeat-activity signal only. It does not infer poor quality,
    supplier fault or financial loss from a return record.
    """
    columns = ["supplier_id", "supplier", "return_count", "return_qty",
               "return_ids", "reasons", "evidence"]
    if frame.empty or not {"supplier_id", "return_id"}.issubset(frame.columns):
        return pd.DataFrame(columns=columns)
    work = frame.copy()
    work["_supplier_key"] = work["supplier_id"].astype("string").str.strip()
    work["_return_key"] = work["return_id"].astype("string").str.strip()
    work = work[
        work["_supplier_key"].notna() & work["_supplier_key"].ne("")
        & work["_return_key"].notna() & work["_return_key"].ne("")
    ].copy()
    if work.empty:
        return pd.DataFrame(columns=columns)
    rows = []
    for supplier_id, group in work.groupby("_supplier_key", sort=True):
        unique = group.drop_duplicates("_return_key")
        count = unique["_return_key"].nunique()
        if count < 2:
            continue
        qty = pd.to_numeric(unique.get("return_qty", pd.Series(index=unique.index, dtype=float)), errors="coerce").sum(min_count=1)
        reasons = []
        if "return_reason" in unique.columns:
            reasons = sorted({str(v).strip() for v in unique["return_reason"].dropna() if str(v).strip()})
        supplier_name = ""
        if "supplier" in unique.columns:
            names = sorted({str(v).strip() for v in unique["supplier"].dropna() if str(v).strip()})
            if len(names) == 1:
                supplier_name = names[0]
        ids = sorted(unique["_return_key"].astype(str).unique().tolist())
        rows.append({
            "supplier_id": supplier_id, "supplier": supplier_name or supplier_id,
            "return_count": count, "return_qty": qty,
            "return_ids": ids, "reasons": reasons,
            "evidence": f"{count} distinct return/dispute records are linked to this supplier; review return reasons, accepted quantities, quality inspection records and credit notes",
        })
    return pd.DataFrame(rows, columns=columns)

def detect_rejected_or_poor_quality_receipts(frame: pd.DataFrame) -> pd.DataFrame:
    """Flag receipt records explicitly marked rejected or poor quality.

    Requires an explicit quality_status. Quantity fields are included as
    supporting context only; absence of a status never implies rejection.
    """
    columns = [
        "control", "source_row", "receipt_id", "po_id", "supplier_id",
        "product_id", "quality_status", "rejected_qty", "accepted_qty",
        "evidence",
    ]
    if frame.empty or "quality_status" not in frame.columns:
        return pd.DataFrame(columns=columns)
    status = frame["quality_status"].astype("string").str.strip().str.casefold()
    rejected_statuses = {
        "rejected", "poor", "poor quality", "failed", "damaged",
        "defective", "unsatisfactory", "not accepted",
    }
    mask = status.isin(rejected_statuses)
    rows = []
    for idx in frame.index[mask]:
        row = frame.loc[idx]
        rejected_qty = pd.to_numeric(
            pd.Series([row.get("rejected_qty")]), errors="coerce"
        ).iloc[0]
        accepted_qty = pd.to_numeric(
            pd.Series([row.get("accepted_qty")]), errors="coerce"
        ).iloc[0]
        rows.append({
            "control": "Rejected or poor-quality receipt",
            "source_row": int(idx) if str(idx).lstrip("-").isdigit() else str(idx),
            "receipt_id": str(row.get("receipt_id", "")),
            "po_id": str(row.get("po_id", "")),
            "supplier_id": str(row.get("supplier_id", "")),
            "product_id": str(row.get("product_id", "")),
            "quality_status": str(row["quality_status"]),
            "rejected_qty": float(rejected_qty) if pd.notna(rejected_qty) else None,
            "accepted_qty": float(accepted_qty) if pd.notna(accepted_qty) else None,
            "evidence": "Receipt record explicitly marks quality as rejected or unsatisfactory; verify inspection report, acceptance criteria and any replacement or credit note",
        })
    return pd.DataFrame(rows, columns=columns)


def detect_purchases_against_rejected_requisitions(
    orders: pd.DataFrame, requisitions: pd.DataFrame
) -> pd.DataFrame:
    """Flag POs linked to requisitions explicitly marked rejected or declined.

    A stable requisition ID and an explicit rejection status are required.
    Repeated requisition lines are allowed when their status is consistent;
    conflicting statuses for one requisition ID are excluded as ambiguous.
    """
    columns = [
        "control", "source_row", "po_id", "requisition_id", "supplier",
        "requisition_status", "evidence",
    ]
    required_orders = {"requisition_id"}
    required_requisitions = {"requisition_id", "requisition_status"}
    if (
        orders.empty or requisitions.empty
        or not required_orders.issubset(orders.columns)
        or not required_requisitions.issubset(requisitions.columns)
    ):
        return pd.DataFrame(columns=columns)

    req = requisitions[["requisition_id", "requisition_status"]].copy()
    req["_req_key"] = req["requisition_id"].astype("string").str.strip().str.casefold()
    req["_status"] = req["requisition_status"].astype("string").str.strip().str.casefold()
    req = req[
        req["_req_key"].notna() & req["_req_key"].ne("")
        & req["_status"].notna() & req["_status"].ne("")
    ]
    rejected_statuses = {"rejected", "declined", "denied"}
    status_sets = req.groupby("_req_key")["_status"].agg(lambda values: set(values))
    unambiguous = {
        key: next(iter(statuses))
        for key, statuses in status_sets.items()
        if len(statuses) == 1 and next(iter(statuses)) in rejected_statuses
    }
    if not unambiguous:
        return pd.DataFrame(columns=columns)

    work = orders.copy()
    work["_req_key"] = work["requisition_id"].astype("string").str.strip().str.casefold()
    work["_matched_status"] = work["_req_key"].map(unambiguous)
    matched = work[work["_matched_status"].notna()]
    rows = []
    for idx, row in matched.iterrows():
        rows.append({
            "control": "Purchase against rejected requisition",
            "source_row": int(idx) if str(idx).lstrip("-").isdigit() else str(idx),
            "po_id": str(row.get("po_id", "")),
            "requisition_id": str(row.get("requisition_id", "")),
            "supplier": str(row.get("supplier", "")),
            "requisition_status": str(row["_matched_status"]),
            "evidence": (
                "The purchase order references a requisition explicitly marked "
                "rejected, declined or denied in the supplied requisitions dataset; "
                "verify status chronology, any later approval or authorised override."
            ),
        })
    return pd.DataFrame(rows, columns=columns)


def detect_invoice_quantity_overbilling(
    invoices: pd.DataFrame, receipts: pd.DataFrame, tolerance: float = 0.0
) -> pd.DataFrame:
    """Compare invoiced quantities with accepted/received quantities.

    Reconciliation is restricted to comparable supplier, currency and unit
    context whenever those fields are supplied. Product-level matching is used
    when product identifiers are available; PO-level fallback is reserved for
    datasets with no usable product identifiers on either side.
    """
    columns = [
        "control", "po_id", "product_id", "supplier", "currency",
        "unit_of_measure", "invoice_qty", "accepted_qty", "overbilled_qty",
        "evidence",
    ]
    if invoices.empty or receipts.empty:
        return pd.DataFrame(columns=columns)
    if not {"po_id", "invoice_qty"}.issubset(invoices.columns):
        return pd.DataFrame(columns=columns)
    receipt_qty = (
        "accepted_qty" if "accepted_qty" in receipts.columns
        else "received_qty" if "received_qty" in receipts.columns
        else None
    )
    if receipt_qty is None or "po_id" not in receipts.columns:
        return pd.DataFrame(columns=columns)

    invoice, receipt = invoices.copy(), receipts.copy()
    context = []
    has_supplier_ids = (
        "supplier_id" in invoice.columns and "supplier_id" in receipt.columns
    )
    has_supplier_names = (
        "supplier" in invoice.columns and "supplier" in receipt.columns
    )
    any_supplier_context = bool(
        {"supplier_id", "supplier"} & (set(invoice.columns) | set(receipt.columns))
    )
    if has_supplier_ids:
        context.append("supplier_id")
    elif has_supplier_names:
        context.append("supplier")
    elif any_supplier_context:
        return pd.DataFrame(columns=columns)

    for column in ("currency", "unit_of_measure"):
        left_present, right_present = column in invoice.columns, column in receipt.columns
        if left_present != right_present:
            return pd.DataFrame(columns=columns)
        if left_present:
            context.append(column)

    invoice["_qty"] = pd.to_numeric(invoice["invoice_qty"], errors="coerce")
    receipt["_qty"] = pd.to_numeric(receipt[receipt_qty], errors="coerce")
    invoice["_po_key"] = _normalise_text(invoice["po_id"])
    receipt["_po_key"] = _normalise_text(receipt["po_id"])
    invoice_valid = invoice["_po_key"].notna() & invoice["_po_key"].ne("")
    invoice_valid &= invoice["_qty"].notna() & (invoice["_qty"] >= 0)
    receipt_valid = receipt["_po_key"].notna() & receipt["_po_key"].ne("")
    receipt_valid &= receipt["_qty"].notna() & (receipt["_qty"] >= 0)

    if "quality_status" in receipt.columns:
        quality = _normalise_text(receipt["quality_status"])
        receipt_valid &= ~quality.isin({
            "rejected", "poor", "poor quality", "failed", "damaged",
            "defective", "unsatisfactory", "not accepted",
        })

    keys = ["_po_key"]
    for column in context:
        key = f"_{column}_key"
        invoice[key] = _normalise_text(invoice[column])
        receipt[key] = _normalise_text(receipt[column])
        invoice_valid &= invoice[key].notna() & invoice[key].ne("")
        receipt_valid &= receipt[key].notna() & receipt[key].ne("")
        keys.append(key)

    invoice_has_product = "product_id" in invoice.columns
    receipt_has_product = "product_id" in receipt.columns
    if invoice_has_product != receipt_has_product:
        return pd.DataFrame(columns=columns)
    product_available = invoice_has_product and receipt_has_product
    if product_available:
        invoice["_product_key"] = _normalise_text(invoice["product_id"])
        receipt["_product_key"] = _normalise_text(receipt["product_id"])
        invoice_products = invoice.loc[invoice_valid, "_product_key"]
        receipt_products = receipt.loc[receipt_valid, "_product_key"]
        any_product_key = (
            invoice_products.notna().any() or receipt_products.notna().any()
        )
        if any_product_key:
            invoice_valid &= invoice["_product_key"].notna() & invoice["_product_key"].ne("")
            receipt_valid &= receipt["_product_key"].notna() & receipt["_product_key"].ne("")
            keys.append("_product_key")

    invoice_rows = invoice.loc[invoice_valid]
    receipt_rows = receipt.loc[receipt_valid]
    invoiced = invoice_rows.groupby(keys, dropna=False)["_qty"].sum().rename("invoice_qty")
    accepted = receipt_rows.groupby(keys, dropna=False)["_qty"].sum().rename("accepted_qty")
    matched = pd.concat([invoiced, accepted], axis=1).dropna()

    display_columns = {}
    for column in ("supplier_id", "supplier", "currency", "unit_of_measure", "product_id"):
        if column in invoice_rows.columns:
            display_columns[column] = invoice_rows.groupby(keys, dropna=False)[column].first()
        elif column in receipt_rows.columns:
            display_columns[column] = receipt_rows.groupby(keys, dropna=False)[column].first()

    rows = []
    for key, row in matched.iterrows():
        difference = float(row["invoice_qty"] - row["accepted_qty"])
        if difference <= float(tolerance):
            continue
        key_values = key if isinstance(key, tuple) else (key,)
        values = {name: series.get(key) for name, series in display_columns.items()}
        supplier = values.get("supplier") or values.get("supplier_id") or ""
        currency = values.get("currency") or ""
        unit = values.get("unit_of_measure") or ""
        product = (
            key_values[keys.index("_product_key")] if "_product_key" in keys else ""
        )
        rows.append({
            "control": "Invoice quantity exceeds accepted receipt",
            "po_id": str(key_values[0]),
            "product_id": str(product),
            "supplier": str(supplier),
            "currency": str(currency),
            "unit_of_measure": str(unit),
            "invoice_qty": float(row["invoice_qty"]),
            "accepted_qty": float(row["accepted_qty"]),
            "overbilled_qty": difference,
            "evidence": (
                f"Matched invoice lines total {row['invoice_qty']:g} while confirmed "
                f"accepted receipt records total {row['accepted_qty']:g}; "
                f"supplier {supplier or 'not recorded'}, currency {currency or 'not recorded'}, "
                f"unit {unit or 'not recorded'}. Verify credit notes, replacement "
                "deliveries, unit conversion and receipt coverage."
            ),
        })
    return pd.DataFrame(rows, columns=columns)

def detect_purchase_commitments_over_budget(orders: pd.DataFrame, budgets: pd.DataFrame) -> pd.DataFrame:
    """Compare dated PO commitments with explicitly approved budgets, not actual spend."""
    cols = ["budget_id", "period_start", "period_end", "currency", "budget_amount", "committed_amount", "overrun_amount", "commitment_basis", "evidence"]
    required = {"budget_amount", "period_start", "period_end", "budget_status", "currency"}
    if orders.empty or budgets.empty or not required.issubset(budgets.columns) or not {"po_date", "currency"}.issubset(orders.columns):
        return pd.DataFrame(columns=cols)
    estimated = "po_total_amount" not in orders
    if estimated and not {"ordered_qty", "po_unit_price"}.issubset(orders.columns):
        return pd.DataFrame(columns=cols)
    po = orders.copy()
    po["_date"] = pd.to_datetime(po["po_date"], errors="coerce")
    po["_currency"] = po["currency"].astype("string").str.strip().str.upper()
    po["_amount"] = (pd.to_numeric(po["ordered_qty"], errors="coerce") * pd.to_numeric(po["po_unit_price"], errors="coerce")) if estimated else pd.to_numeric(po["po_total_amount"], errors="coerce")
    if "po_status" in po:
        st = po["po_status"].astype("string").str.strip().str.casefold()
        po = po[~st.isin({"cancelled", "canceled", "void", "voided", "rejected"})]
    po = po[po["_date"].notna() & po["_currency"].notna() & po["_currency"].ne("") & po["_amount"].notna() & (po["_amount"] >= 0)]
    bg = budgets.copy()
    bg["_start"] = pd.to_datetime(bg["period_start"], errors="coerce")
    bg["_end"] = pd.to_datetime(bg["period_end"], errors="coerce")
    bg["_amount"] = pd.to_numeric(bg["budget_amount"], errors="coerce")
    bg["_currency"] = bg["currency"].astype("string").str.strip().str.upper()
    st = bg["budget_status"].astype("string").str.strip().str.casefold()
    bg = bg[st.isin({"approved", "active", "authorised", "authorized"}) & bg["_start"].notna() & bg["_end"].notna() & (bg["_end"] >= bg["_start"]) & bg["_amount"].notna() & (bg["_amount"] >= 0) & bg["_currency"].notna() & bg["_currency"].ne("")]
    if "budget_id" in bg:
        bg["_key"] = bg["budget_id"].astype("string").str.strip()
        bg = bg[bg["_key"].notna() & bg["_key"].ne("")]
        if bg["_key"].duplicated().any():
            return pd.DataFrame(columns=cols)
    bg = bg.reset_index(drop=True)
    # Overlapping approved budgets with compatible scopes can count the same
    # purchase orders more than once. Do not issue an overrun finding for
    # either budget until the source scopes are made unambiguous.
    scope_fields = ("department", "category", "branch_id")
    ambiguous_budget_positions = set()
    for left in range(len(bg)):
        first = bg.iloc[left]
        for right in range(left + 1, len(bg)):
            second = bg.iloc[right]
            if first["_currency"] != second["_currency"]:
                continue
            if first["_start"] > second["_end"] or second["_start"] > first["_end"]:
                continue
            scopes_conflict = False
            for field in scope_fields:
                first_value = first.get(field)
                second_value = second.get(field)
                first_set = pd.notna(first_value) and str(first_value).strip()
                second_set = pd.notna(second_value) and str(second_value).strip()
                if first_set and second_set and str(first_value).strip().casefold() != str(second_value).strip().casefold():
                    scopes_conflict = True
                    break
            if not scopes_conflict:
                ambiguous_budget_positions.update((left, right))

    rows = []
    for position, (_, b) in enumerate(bg.iterrows()):
        if position in ambiguous_budget_positions:
            continue
        m = po[(po["_date"] >= b["_start"]) & (po["_date"] <= b["_end"]) & (po["_currency"] == b["_currency"])].copy()
        ambiguous = False
        for field in ("department", "category", "branch_id"):
            value = b.get(field)
            if pd.notna(value) and str(value).strip():
                if field not in m:
                    ambiguous = True
                    break
                m = m[m[field].astype("string").str.strip().str.casefold() == str(value).strip().casefold()]
        if ambiguous or m.empty or ("po_id" in m and m["po_id"].dropna().duplicated().any()):
            continue
        total = float(m["_amount"].sum())
        over = total - float(b["_amount"])
        if over <= 0:
            continue
        rows.append({"budget_id": str(b.get("budget_id", "")), "period_start": b["_start"], "period_end": b["_end"], "currency": str(b["_currency"]), "budget_amount": float(b["_amount"]), "committed_amount": total, "overrun_amount": over, "commitment_basis": "estimated from ordered quantity × PO unit price" if estimated else "recorded PO total", "evidence": f"Approved budget {b['_amount']:g} {b['_currency']} is exceeded by PO commitments of {total:g} {b['_currency']} from {b['_start'].date()} to {b['_end'].date()}; this is committed value, not paid expenditure. Verify scope, amendments, cancellations and period boundaries."})
    return pd.DataFrame(rows, columns=cols)


def detect_unapproved_price_amendments(frame: pd.DataFrame) -> pd.DataFrame:
    """Flag price amendments explicitly marked as unapproved or rejected.

    Blank/unknown approval states are not treated as approval. Only explicit
    non-approved states are findings; missing status is reported as a coverage
    limitation by the caller/readiness layer.
    """
    columns = [
        "control", "amendment_id", "po_id", "contract_id", "supplier_id",
        "product_id", "original_unit_price", "amended_unit_price",
        "difference_per_unit", "approval_status", "effective_date", "evidence",
    ]
    required = {"approval_status", "amended_unit_price"}
    if frame.empty or not required.issubset(frame.columns):
        return pd.DataFrame(columns=columns)
    work = frame.copy()
    status = work["approval_status"].astype("string").str.strip().str.casefold()
    rejected = {
        "pending", "rejected", "declined", "denied", "not approved",
        "unapproved", "unauthorised", "unauthorized", "draft",
    }
    mask = status.isin(rejected)
    amended = pd.to_numeric(work["amended_unit_price"], errors="coerce")
    original = pd.to_numeric(
        work["original_unit_price"] if "original_unit_price" in work else pd.Series(index=work.index, dtype="float64"),
        errors="coerce",
    )
    rows = []
    for idx in work.index[mask & amended.notna() & (amended >= 0)]:
        row = work.loc[idx]
        old = original.loc[idx]
        new = amended.loc[idx]
        difference = float(new - old) if pd.notna(old) and old >= 0 else float("nan")
        rows.append({
            "control": "Unapproved price amendment",
            "amendment_id": str(row.get("amendment_id", "")),
            "po_id": str(row.get("po_id", "")),
            "contract_id": str(row.get("contract_id", "")),
            "supplier_id": str(row.get("supplier_id", "")),
            "product_id": str(row.get("product_id", "")),
            "original_unit_price": float(old) if pd.notna(old) and old >= 0 else float("nan"),
            "amended_unit_price": float(new),
            "difference_per_unit": difference,
            "approval_status": str(row.get("approval_status", "")),
            "effective_date": row.get("effective_date"),
            "evidence": (
                f"Price amendment {row.get('amendment_id', 'not identified')} has approval status "
                f"{row.get('approval_status')!r}; amended unit price {new:g}. "
                "Verify delegated authority, signed approval and whether the amended price was applied."
            ),
        })
    return pd.DataFrame(rows, columns=columns)


def compare_supplier_quotations(frame: pd.DataFrame) -> pd.DataFrame:
    """Compare quotes within matching requisition/product/currency/unit groups.

    One latest dated quote per supplier is used. Without quote dates, duplicate
    supplier quotes make the comparison ambiguous and that group is skipped.
    This is a competitiveness signal, not proof of savings or misconduct.
    """
    columns = ["control", "requisition_id", "product_key", "currency", "unit_of_measure",
               "supplier_count", "lowest_supplier", "lowest_quote", "highest_supplier",
               "highest_quote", "spread_amount", "spread_pct", "quote_date", "evidence"]
    if frame.empty:
        return pd.DataFrame(columns=columns)
    product_field = "product_id" if "product_id" in frame.columns else "product" if "product" in frame.columns else None
    supplier_field = "supplier_id" if "supplier_id" in frame.columns else "supplier" if "supplier" in frame.columns else None
    if product_field is None or supplier_field is None or not {"requisition_id", "currency", "quote_unit_price"}.issubset(frame.columns):
        return pd.DataFrame(columns=columns)
    work = frame.copy()
    for field in ("requisition_id", product_field, supplier_field, "currency"):
        work[field] = work[field].astype("string").str.strip()
    work["_price"] = pd.to_numeric(work["quote_unit_price"], errors="coerce")
    work["_currency"] = work["currency"].str.upper()
    work["_product"] = work[product_field].str.casefold()
    work["_supplier"] = work[supplier_field].str.casefold()
    work["_unit"] = work["unit_of_measure"].astype("string").str.strip().str.casefold() if "unit_of_measure" in work else ""
    valid = (work["requisition_id"].notna() & work["requisition_id"].ne("")
             & work["_product"].notna() & work["_product"].ne("")
             & work["_supplier"].notna() & work["_supplier"].ne("")
             & work["_currency"].notna() & work["_currency"].ne("")
             & work["_price"].notna() & (work["_price"] >= 0))
    work = work.loc[valid].copy()
    rows = []
    for keys, group in work.groupby(["requisition_id", "_product", "_currency", "_unit"], dropna=False, sort=False):
        if group["_supplier"].nunique() < 2:
            continue
        if group["_supplier"].duplicated(keep=False).any():
            if "quote_date" not in group.columns:
                continue
            group["_date"] = pd.to_datetime(group["quote_date"], errors="coerce")
            if group["_date"].isna().any():
                continue
            group = group.sort_values("_date").drop_duplicates("_supplier", keep="last")
        if group["_supplier"].nunique() < 2:
            continue
        low, high = group.loc[group["_price"].idxmin()], group.loc[group["_price"].idxmax()]
        lowest, highest = float(low["_price"]), float(high["_price"])
        spread = highest - lowest
        pct = spread / lowest * 100.0 if lowest > 0 else float("nan")
        dates = pd.to_datetime(group["quote_date"], errors="coerce").dropna() if "quote_date" in group else pd.Series(dtype="datetime64[ns]")
        req, product, currency, unit = keys
        evidence = (f"{group['_supplier'].nunique()} comparable supplier quotes for requisition {req}, product {product}, currency {currency}, unit {unit or 'not recorded'}. Lowest {lowest:g} ({low[supplier_field]}); highest {highest:g} ({high[supplier_field]}). Price spread {spread:g} ({pct:.1f}% above the lowest quote)."
                    if pd.notna(pct) else f"{group['_supplier'].nunique()} comparable quotes; lowest {lowest:g}, highest {highest:g}; percentage spread unavailable because the lowest quote is zero.")
        rows.append({
            "control": "Supplier quotation comparison", "requisition_id": str(req),
            "product_key": str(product), "currency": str(currency), "unit_of_measure": str(unit),
            "supplier_count": int(group["_supplier"].nunique()),
            "lowest_supplier": str(low[supplier_field]), "lowest_quote": lowest,
            "highest_supplier": str(high[supplier_field]), "highest_quote": highest,
            "spread_amount": spread, "spread_pct": pct,
            "quote_date": dates.max() if not dates.empty else None, "evidence": evidence,
        })
    return pd.DataFrame(rows, columns=columns)
