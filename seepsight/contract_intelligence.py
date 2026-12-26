"""Contract-register intelligence with conservative PO linkage and date status."""
from __future__ import annotations

import pandas as pd


def _norm(series):
    return series.astype("string").str.strip().str.casefold()


def analyse_contracts(contracts: pd.DataFrame, orders: pd.DataFrame | None = None,
                     as_of=None) -> dict:
    """Summarise contract validity and PO linkage without inventing coverage."""
    columns = [
        "contract_id", "supplier", "status", "start_date", "end_date",
        "linked_purchase_orders", "evidence",
    ]
    if not isinstance(contracts, pd.DataFrame) or contracts.empty:
        return {
            "summary": "No contract register is available; contract coverage and validity cannot be assessed.",
            "table": pd.DataFrame(columns=columns),
            "metrics": {"contracts": 0, "active": 0, "expired": 0,
                        "not_yet_effective": 0, "unknown_dates": 0,
                        "ambiguous_contract_ids": 0, "linked_pos": 0,
                        "orders_without_contract_id": 0, "unmatched_contract_references": 0},
        }
    required = {"contract_id"}
    if not required.issubset(contracts.columns):
        return {
            "summary": "Contract intelligence is inconclusive: the register has no contract_id field.",
            "table": pd.DataFrame(columns=columns),
            "metrics": {"contracts": 0, "active": 0, "expired": 0,
                        "not_yet_effective": 0, "unknown_dates": 0,
                        "ambiguous_contract_ids": 0, "linked_pos": 0,
                        "orders_without_contract_id": 0, "unmatched_contract_references": 0},
        }

    reference_date = pd.Timestamp(as_of).normalize() if as_of is not None else pd.Timestamp.today().normalize()
    work = contracts.copy()
    work["_contract_key"] = _norm(work["contract_id"])
    work = work[work["_contract_key"].notna() & work["_contract_key"].ne("")].copy()
    rows = []
    ambiguous = 0
    linked_po_ids = set()
    order_ids_without_contract = 0
    unmatched_refs = 0
    order_links = {}

    valid_orders = isinstance(orders, pd.DataFrame) and not orders.empty and "contract_id" in orders.columns
    if valid_orders:
        order_work = orders.copy()
        order_work["_contract_key"] = _norm(order_work["contract_id"])
        if "po_id" in order_work.columns:
            po_id = order_work["po_id"].astype("string").str.strip()
            order_work["_po_key"] = po_id.where(po_id.ne(""), other=pd.NA)
        else:
            order_work["_po_key"] = pd.Series(order_work.index.astype(str), index=order_work.index)
        if "supplier_id" in work.columns and "supplier_id" in order_work.columns:
            contract_supplier = _norm(work["supplier_id"])
            order_supplier = _norm(order_work["supplier_id"])
            supplier_key = "supplier_id"
        elif "supplier" in work.columns and "supplier" in order_work.columns:
            contract_supplier = _norm(work["supplier"])
            order_supplier = _norm(order_work["supplier"])
            supplier_key = "supplier"
        else:
            contract_supplier = order_supplier = None
            supplier_key = None
        order_work = order_work[order_work["_contract_key"].notna() & order_work["_contract_key"].ne("")]
        for key, group in order_work.groupby("_contract_key", dropna=False):
            order_links[str(key)] = group
        order_ids_without_contract = int((~order_work.index.isin(order_work.index)).sum()) if False else 0
        raw_contract = orders["contract_id"].astype("string").str.strip()
        order_ids_without_contract = int((raw_contract.isna() | raw_contract.eq("")).sum())
        register_keys = set(work["_contract_key"])
        referenced = set(order_work["_contract_key"])
        unmatched_refs = len(referenced - register_keys)

    counts = {"Active": 0, "Expired": 0, "Not yet effective": 0, "Unknown dates": 0, "Ambiguous": 0}
    for key, group in work.groupby("_contract_key", sort=False):
        contract_ids = group["contract_id"].dropna().astype(str).str.strip().unique()
        supplier_col = "supplier_id" if "supplier_id" in group.columns else "supplier" if "supplier" in group.columns else None
        supplier_values = group[supplier_col].dropna().astype(str).str.strip().unique() if supplier_col else []
        start_values = pd.to_datetime(group.get("contract_start_date", pd.Series(index=group.index, dtype="object")), errors="coerce").dropna().unique()
        end_values = pd.to_datetime(group.get("contract_end_date", pd.Series(index=group.index, dtype="object")), errors="coerce").dropna().unique()
        conflict = len(supplier_values) > 1 or len(start_values) > 1 or len(end_values) > 1
        if conflict:
            status = "Ambiguous"
            ambiguous += 1
        else:
            start = pd.Timestamp(start_values[0]) if len(start_values) else pd.NaT
            end = pd.Timestamp(end_values[0]) if len(end_values) else pd.NaT
            if pd.isna(start) or pd.isna(end) or start > end:
                status = "Unknown dates"
            elif reference_date < start:
                status = "Not yet effective"
            elif reference_date > end:
                status = "Expired"
            else:
                status = "Active"
        counts[status] += 1

        links = order_links.get(str(key), pd.DataFrame()) if valid_orders else pd.DataFrame()
        if not links.empty and supplier_key:
            target_supplier = str(supplier_values[0]).strip().casefold() if len(supplier_values) == 1 else ""
            links = links[order_supplier.loc[links.index].eq(target_supplier)]
        po_count = int(links["_po_key"].dropna().nunique()) if not links.empty else 0
        linked_po_ids.update(links["_po_key"].dropna().astype(str).tolist() if not links.empty else [])
        rows.append({
            "contract_id": str(contract_ids[0]) if len(contract_ids) else str(key),
            "supplier": str(supplier_values[0]) if len(supplier_values) == 1 else "",
            "status": status,
            "start_date": str(pd.Timestamp(start).date()) if "start" in locals() and pd.notna(start) else "",
            "end_date": str(pd.Timestamp(end).date()) if "end" in locals() and pd.notna(end) else "",
            "linked_purchase_orders": po_count,
            "evidence": (
                "Conflicting register rows; contract identity or validity requires reconciliation."
                if status == "Ambiguous" else
                "Dates or date order are incomplete; validity is unknown."
                if status == "Unknown dates" else
                "Status derived from recorded effective dates; confirm amendments and signed contract terms."
            ),
        })
    table = pd.DataFrame(rows, columns=columns)
    summary = (
        f"Reviewed {len(table)} contract records: {counts['Active']} active, "
        f"{counts['Expired']} expired, {counts['Not yet effective']} not yet effective, "
        f"{counts['Unknown dates']} with unknown dates and {counts['Ambiguous']} ambiguous IDs. "
    )
    if valid_orders:
        summary += (
            f"{len(linked_po_ids)} unique PO references were linked; "
            f"{order_ids_without_contract} order rows have no contract ID and "
            f"{unmatched_refs} contract IDs referenced by orders are absent from the register. "
        )
    else:
        summary += "No compatible PO table was supplied, so PO linkage was not assessed. "
    summary += "This is register and linkage intelligence, not legal confirmation of contract enforceability."
    metrics = {
        "contracts": int(len(table)),
        "active": int(counts["Active"]),
        "expired": int(counts["Expired"]),
        "not_yet_effective": int(counts["Not yet effective"]),
        "unknown_dates": int(counts["Unknown dates"]),
        "ambiguous_contract_ids": int(ambiguous),
        "linked_pos": int(len(linked_po_ids)),
        "orders_without_contract_id": int(order_ids_without_contract),
        "unmatched_contract_references": int(unmatched_refs),
    }
    return {"summary": summary, "table": table, "metrics": metrics}


def format_contract_intelligence(result: dict) -> str:
    return str(result.get("summary") or "Contract intelligence result unavailable.")
