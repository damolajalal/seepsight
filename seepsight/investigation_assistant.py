"""Evidence-linked procurement investigation assembly.

This module builds a bounded, deterministic investigation pack from a selected
finding. It only joins records on exact shared transaction keys and reports
missing coverage rather than inferring relationships.
"""
import math

import pandas as pd


_TABLE_ALIASES = {
    "purchase_orders": ("purchase_orders", "purchase_order", "orders", "po"),
    "invoices": ("invoices", "invoice"),
    "receipts": ("receipts", "goods_receipts", "grns", "goods_received"),
    "contracts": ("contracts", "contract"),
    "suppliers": ("suppliers", "supplier_master"),
    "supplier_history": ("supplier_month", "supplier_history"),
}
_DATE_FIELDS = (
    "po_date", "order_date", "invoice_date", "received_date",
    "receipt_date", "contract_start_date", "contract_end_date", "month", "period",
)
_ID_FIELDS = {
    "purchase_orders": ("po_id", "order_id"),
    "invoices": ("invoice_id", "invoice_number"),
    "receipts": ("receipt_id", "grn_id"),
    "contracts": ("contract_id",),
    "suppliers": ("supplier_id",),
    "supplier_history": ("supplier_id", "month", "period"),
}


def _frame(value):
    return value if isinstance(value, pd.DataFrame) else pd.DataFrame()


def _value(value):
    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        return ""
    return str(value).strip()


def _table(tables, canonical):
    aliases = _TABLE_ALIASES[canonical]
    for name in aliases:
        value = tables.get(name)
        if isinstance(value, pd.DataFrame):
            return value.copy()
    return pd.DataFrame()


def _exact_values(frame, column):
    if column not in frame.columns:
        return set()
    return {_value(value) for value in frame[column].tolist() if _value(value)}


def _identifier_rows(frame, canonical):
    fields = [name for name in _ID_FIELDS[canonical] if name in frame.columns]
    if not fields:
        return []
    rows = []
    for _, row in frame[fields].drop_duplicates().head(30).iterrows():
        rendered = [f"{field}={_value(row[field])}" for field in fields if _value(row[field])]
        if rendered:
            rows.append(", ".join(rendered))
    return rows


def _chronology(source_name, frame):
    if frame.empty:
        return []
    date_columns = [column for column in _DATE_FIELDS if column in frame.columns]
    if not date_columns:
        return []
    id_columns = [column for column in (
        "finding_id", "po_id", "order_id", "invoice_id", "invoice_number",
        "receipt_id", "grn_id", "contract_id", "supplier_id",
    ) if column in frame.columns]
    events = []
    for _, row in frame.iterrows():
        for date_column in date_columns:
            raw_date = _value(row.get(date_column))
            if not raw_date:
                continue
            parsed = pd.to_datetime(raw_date, errors="coerce", utc=True)
            if pd.isna(parsed):
                continue
            identifiers = [
                f"{column}={_value(row.get(column))}"
                for column in id_columns if _value(row.get(column))
            ]
            events.append({
                "timestamp": parsed,
                "date": raw_date,
                "source": source_name,
                "reference": ", ".join(identifiers) or "No record ID supplied",
                "date_field": date_column,
            })
    return events


def _positive_exposure(finding):
    for field in ("identified_exposure", "leakage"):
        try:
            amount = float(pd.to_numeric(finding.get(field), errors="coerce"))
        except (TypeError, ValueError):
            continue
        if math.isfinite(amount) and amount > 0:
            return amount
    return None



def _number(value):
    try:
        number = float(pd.to_numeric(value, errors="coerce"))
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _invoice_reconciliation(invoices, purchase_orders):
    """Conservative exact-PO invoice checks; duplicate documents are never summed."""
    if invoices.empty:
        return {"status": "unavailable", "checks": [], "duplicate_documents": []}
    invoice_key = next((key for key in ("invoice_number", "invoice_id") if key in invoices.columns), None)
    duplicates = []
    if invoice_key:
        values = invoices[invoice_key].map(_value)
        nonblank = values[values.ne("")]
        for identifier, indexes in nonblank.groupby(nonblank).groups.items():
            group = invoices.loc[indexes]
            if len(group) > 1:
                duplicates.append({"identifier": identifier, "row_count": len(group),
                                    "records": _identifier_rows(group, "invoices")})

    po_key = next((key for key in ("po_id", "order_id") if key in purchase_orders.columns), None)
    inv_po_key = next((key for key in ("po_id", "order_id") if key in invoices.columns), None)
    po_lookup = {}
    if po_key:
        for _, po in purchase_orders.iterrows():
            identifier = _value(po.get(po_key))
            if identifier and identifier not in po_lookup:
                po_lookup[identifier] = po

    checks = []
    for _, invoice in invoices.iterrows():
        ref = _value(invoice.get("invoice_number")) or _value(invoice.get("invoice_id")) or "Invoice without ID"
        po_id = _value(invoice.get(inv_po_key)) if inv_po_key else ""
        po = po_lookup.get(po_id)
        issues = []
        if po is None:
            issues.append("No exact-key purchase-order record is available.")
        else:
            inv_supplier, po_supplier = _value(invoice.get("supplier_id")), _value(po.get("supplier_id"))
            if not inv_supplier or not po_supplier:
                issues.append("Supplier identity comparison unavailable: supplier_id missing.")
            elif inv_supplier != po_supplier:
                issues.append("Supplier ID differs between invoice and purchase order.")

            inv_cur = _value(invoice.get("currency")).upper()
            po_cur = _value(po.get("currency")).upper()
            if not inv_cur or not po_cur:
                issues.append("Currency comparison unavailable; monetary reconciliation withheld.")
            elif inv_cur != po_cur:
                issues.append("Currency mismatch; monetary comparison withheld.")
            else:
                qty = _number(invoice.get("invoice_qty"))
                price = _number(invoice.get("invoice_unit_price"))
                total = _number(invoice.get("invoice_total"))
                if total is None:
                    total = _number(invoice.get("invoice_amount"))
                if qty is None or price is None or total is None:
                    issues.append("Invoice arithmetic check unavailable: quantity, unit price or total is missing.")
                elif not math.isclose(qty * price, total, rel_tol=1e-9, abs_tol=0.01):
                    issues.append("Invoice total does not equal billed quantity multiplied by billed unit price.")
                ordered = _number(po.get("ordered_qty"))
                po_price = _number(po.get("po_unit_price"))
                if qty is not None and ordered is not None and not math.isclose(qty, ordered, rel_tol=1e-9, abs_tol=0.000001):
                    issues.append("Billed quantity differs from ordered quantity.")
                if price is not None and po_price is not None and not math.isclose(price, po_price, rel_tol=1e-9, abs_tol=0.01):
                    issues.append("Billed unit price differs from PO unit price.")
        checks.append({"invoice": ref, "po_id": po_id, "status": "review" if issues else "matched", "issues": issues})
    status = "review" if duplicates or any(item["status"] != "matched" for item in checks) else "matched"
    return {"status": status, "checks": checks, "duplicate_documents": duplicates}


def investigate_finding(workspace, finding_id, max_rows=30):
    """Assemble linked records for one exact finding ID.

    Joins:
    * evidence to transaction tables only through exact po_id/order_id values;
    * contracts to evidence only through supplier_id present on both sides.
    Supplier names and partial identifiers are never used as join keys.
    """
    workspace = workspace if isinstance(workspace, dict) else {}
    finding_id = _value(finding_id)
    findings = _frame(workspace.get("findings"))
    evidence_all = _frame(workspace.get("evidence"))
    if not finding_id or "finding_id" not in findings.columns:
        return {"status": "insufficient_evidence", "message": "A valid finding ID is required."}
    selected = findings[findings["finding_id"].map(_value) == finding_id]
    if len(selected) != 1:
        return {
            "status": "insufficient_evidence",
            "message": "The finding ID did not resolve to exactly one saved finding.",
        }
    finding = selected.iloc[0].to_dict()
    evidence = (
        evidence_all[evidence_all["finding_id"].map(_value) == finding_id].copy()
        if "finding_id" in evidence_all.columns else pd.DataFrame()
    )
    po_column = next((column for column in ("po_id", "order_id") if column in evidence.columns), None)
    po_ids = _exact_values(evidence, po_column) if po_column else set()
    tables = workspace.get("supplemental_tables")
    tables = tables if isinstance(tables, dict) else {}

    linked = {"purchase_orders": pd.DataFrame(), "invoices": pd.DataFrame(),
              "receipts": pd.DataFrame(), "contracts": pd.DataFrame(),
              "suppliers": pd.DataFrame(), "supplier_history": pd.DataFrame()}
    for canonical in ("purchase_orders", "invoices", "receipts"):
        frame = _table(tables, canonical)
        key = next((column for column in ("po_id", "order_id") if column in frame.columns), None)
        if key and po_ids:
            linked[canonical] = frame[frame[key].map(_value).isin(po_ids)].copy()

    supplier_ids = _exact_values(evidence, "supplier_id")
    supplier_frame = _table(tables, "suppliers")
    if "supplier_id" in supplier_frame.columns and supplier_ids:
        linked["suppliers"] = supplier_frame[
            supplier_frame["supplier_id"].map(_value).isin(supplier_ids)
        ].copy()

    supplier_history = _table(tables, "supplier_history")
    if supplier_history.empty:
        supplier_history = _frame(workspace.get("supplier_month"))
    if "supplier_id" in supplier_history.columns and supplier_ids:
        linked["supplier_history"] = supplier_history[
            supplier_history["supplier_id"].map(_value).isin(supplier_ids)
        ].copy()

    contract_frame = _table(tables, "contracts")
    contract_ids = supplier_ids
    if "supplier_id" in contract_frame.columns and contract_ids:
        linked["contracts"] = contract_frame[
            contract_frame["supplier_id"].map(_value).isin(contract_ids)
        ].copy()

    invoice_reconciliation = _invoice_reconciliation(linked["invoices"], linked["purchase_orders"])

    coverage = {
        "finding_evidence_rows": len(evidence),
        "purchase_orders": len(po_ids),
        "linked_purchase_order_rows": len(linked["purchase_orders"]),
        "linked_invoice_rows": len(linked["invoices"]),
        "linked_receipt_rows": len(linked["receipts"]),
        "linked_contract_rows": len(linked["contracts"]),
        "linked_supplier_rows": len(linked["suppliers"]),
        "supplier_history_rows": len(linked["supplier_history"]),
    }
    missing = []
    if evidence.empty:
        missing.append("No evidence rows are linked to this finding ID.")
    if not po_ids:
        missing.append("No exact PO/order identifier is available in the finding evidence.")
    for canonical, label in (
        ("purchase_orders", "purchase-order records"),
        ("invoices", "invoice records"),
        ("receipts", "goods-receipt records"),
    ):
        if not linked[canonical].empty:
            continue
        if not _table(tables, canonical).empty:
            missing.append(f"No {label} could be linked using an exact PO/order key.")
        else:
            missing.append(f"No {label} table is available in this workspace.")
    if linked["contracts"].empty:
        if contract_frame.empty:
            missing.append("No contract table is available in this workspace.")
        elif not contract_ids:
            missing.append("Contract linkage is unverified: no shared supplier_id exists in finding evidence.")
        else:
            missing.append("No contract matched the exact supplier_id values in the finding evidence.")

    if linked["suppliers"].empty:
        missing.append("No supplier master record matched the exact supplier_id values in finding evidence.")
    if linked["supplier_history"].empty:
        missing.append("No supplier history rows matched the exact supplier_id values in finding evidence.")

    events = []
    for name, frame in (
        ("Finding evidence", evidence),
        ("Purchase order", linked["purchase_orders"]),
        ("Invoice", linked["invoices"]),
        ("Goods receipt", linked["receipts"]),
        ("Contract", linked["contracts"]),
        ("Supplier history", linked["supplier_history"]),
    ):
        events.extend(_chronology(name, frame))
    events.sort(key=lambda item: item["timestamp"])
    chronology = [
        {key: event[key] for key in ("date", "source", "reference", "date_field")}
        for event in events[:max_rows]
    ]

    facts = [
        f"Finding {finding_id} resolves to one saved finding record.",
        f"The finding has {len(evidence)} evidence row(s) linked by exact finding_id.",
        f"The evidence identifies {len(po_ids)} distinct PO/order reference(s).",
    ]
    if len(chronology):
        facts.append(f"{len(chronology)} dated source-record event(s) were assembled into the chronology.")
    else:
        missing.append("No usable dates were found in the linked source records.")

    return {
        "status": "success" if not evidence.empty else "insufficient_evidence",
        "finding": finding,
        "finding_id": finding_id,
        "coverage": coverage,\n        "invoice_reconciliation": invoice_reconciliation,
        "facts": facts,
        "missing_evidence": missing,
        "chronology": chronology,
        "references": {
            canonical: _identifier_rows(frame, canonical)
            for canonical, frame in linked.items()
        },
        "evidence_references": _identifier_rows(evidence, "purchase_orders"),
        "potential_exposure": _positive_exposure(finding),
        "currency": _value(workspace.get("cur")),
        "limitations": [
            "Only exact finding_id, PO/order keys and shared supplier_id values were used.",
            "Supplier-name similarity and incomplete keys were not used to create links.",
            "The assembled records do not establish intent, misconduct or root cause.",
            "A recorded potential exposure is not a confirmed loss.",
        ],
    }


def format_investigation(result):
    """Format an investigation pack without adding unsupported conclusions."""
    if not isinstance(result, dict) or result.get("status") not in ("success", "insufficient_evidence"):
        return "A transaction investigation could not be assembled from the supplied workspace."
    finding_id = result.get("finding_id") or "unresolved"
    lines = [f"**Investigation pack: {finding_id}**"]
    coverage = result.get("coverage") or {}
    lines.append(
        "**Evidence coverage:** "
        + "; ".join(f"{name.replace('_', ' ')}: {count}" for name, count in coverage.items())
    )
    exposure = result.get("potential_exposure")
    if exposure is not None:
        lines.append(
            f"**Recorded potential exposure:** {result.get('currency') or ''} {exposure:,.2f}; "
            "this is an amount for investigation, not a confirmed loss."
        )
    else:
        lines.append(
            "**Recorded potential exposure:** Not quantified in the selected finding; "
            "this does not establish zero financial impact."
        )
    reconciliation = result.get("invoice_reconciliation") or {}
    if reconciliation.get("status") != "unavailable":
        lines.append("**Invoice/PO reconciliation:** " + str(reconciliation.get("status", "unavailable")) + ".")
        for duplicate in reconciliation.get("duplicate_documents", []):
            lines.append("- Possible duplicate invoice document ID " + str(duplicate["identifier"]) + " appears in " + str(duplicate["row_count"]) + " records; verify before counting.")
        for check in reconciliation.get("checks", []):
            for issue in check.get("issues", []):
                lines.append("- " + str(check.get("invoice")) + ": " + str(issue))
    if result.get("facts"):
        lines.append("**Verified facts:** " + " ".join(result["facts"]))
    chronology = result.get("chronology") or []
    if chronology:
        lines.append("**Chronology:**")
        lines.extend(
            f"- {item['date']} · {item['source']} · {item['reference']} ({item['date_field']})"
            for item in chronology
        )
    if result.get("missing_evidence"):
        lines.append("**Missing or unverified evidence:**")
        lines.extend(f"- {item}" for item in result["missing_evidence"])
    if result.get("limitations"):
        lines.append("**Investigation limits:** " + " ".join(result["limitations"]))
    return "\n\n".join(lines)
