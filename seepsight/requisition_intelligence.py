"""Evidence-led purchase requisition lifecycle intelligence.

This module reports recorded requisition states, approval-cycle observations and
PO linkage. It does not infer approval policy, overdue SLAs, or misconduct from
missing workflow data.
"""
import pandas as pd


_STATUS_MAP = {
    "approved": "approved", "authorised": "approved", "authorized": "approved",
    "rejected": "rejected", "declined": "rejected", "denied": "rejected",
    "pending": "pending", "submitted": "pending", "in review": "pending",
    "under review": "pending", "draft": "draft",
    "cancelled": "cancelled", "canceled": "cancelled", "void": "cancelled",
    "withdrawn": "cancelled",
}


def analyse_requisitions(requisitions: pd.DataFrame, orders: pd.DataFrame | None = None):
    """Return deterministic lifecycle summary and a traceable requisition table."""
    columns = [
        "requisition_id", "status", "requisition_date", "approved_date",
        "approval_cycle_days", "linked_purchase_orders", "requester",
        "requesting_department", "estimated_total_amount", "currency",
        "evidence_status",
    ]
    empty = {
        "status": "insufficient_evidence", "summary": "No requisition records are available.",
        "table": pd.DataFrame(columns=columns), "metrics": {},
    }
    if not isinstance(requisitions, pd.DataFrame) or requisitions.empty:
        return empty
    if "requisition_id" not in requisitions.columns:
        return {**empty, "summary": "Requisition records have no requisition_id; lifecycle records cannot be joined or individually traced."}

    work = requisitions.copy()
    work["_id"] = work["requisition_id"].astype("string").str.strip()
    work = work[work["_id"].notna() & work["_id"].ne("") & work["_id"].str.casefold().ne("nan")].copy()
    if work.empty:
        return {**empty, "summary": "No usable requisition identifiers are recorded."}

    status_col = "requisition_status" if "requisition_status" in work.columns else None
    date_col = "requisition_date" if "requisition_date" in work.columns else None
    approved_col = "approved_date" if "approved_date" in work.columns else None
    work["_status_raw"] = work[status_col].astype("string").str.strip().str.casefold() if status_col else pd.Series(pd.NA, index=work.index, dtype="string")
    work["_status"] = work["_status_raw"].map(_STATUS_MAP)
    # Conflicting duplicate requisition IDs are ambiguous and excluded rather
    # than selecting an arbitrary row or status.
    rows = []
    ambiguous_ids = 0
    for req_id, group in work.groupby("_id", sort=False):
        known = set(group["_status"].dropna().tolist())
        if len(known) > 1:
            ambiguous_ids += 1
            continue
        status = next(iter(known), "unknown")
        evidence_notes = []
        def one_consistent_value(field):
            if field not in group.columns:
                return None
            values = group[field].dropna()
            values = values.astype("string").str.strip()
            values = values[values.ne("") & values.str.casefold().ne("nan")].unique()
            if len(values) > 1:
                evidence_notes.append(f"conflicting {field}")
                return None
            return values[0] if len(values) == 1 else None

        def one_consistent_date(field):
            if not field or field not in group.columns:
                return pd.NaT
            values = pd.to_datetime(group[field], errors="coerce").dropna().drop_duplicates()
            if len(values) > 1:
                evidence_notes.append(f"conflicting {field}")
                return pd.NaT
            return values.iloc[0] if len(values) == 1 else pd.NaT

        req_date = one_consistent_date(date_col)
        approved_date = one_consistent_date(approved_col)
        cycle = (approved_date - req_date).total_seconds() / 86400 if pd.notna(req_date) and pd.notna(approved_date) else float("nan")
        evidence_status = "; ".join(evidence_notes) if evidence_notes else "recorded"
        if status == "unknown":
            evidence_status = (evidence_status + "; " if evidence_notes else "") + "status not recorded or unrecognised"
        if pd.notna(cycle) and cycle < 0:
            cycle = float("nan")
            evidence_status = "approval date precedes requisition date; cycle withheld"
        amount_values = pd.to_numeric(group["estimated_total_amount"], errors="coerce").dropna().drop_duplicates() if "estimated_total_amount" in group else pd.Series(dtype="float64")
        amount = amount_values.iloc[0] if len(amount_values) == 1 else float("nan")
        if len(amount_values) > 1:
            evidence_status = (evidence_status + "; " if evidence_status else "") + "conflicting estimated_total_amount"
        rows.append({
            "requisition_id": str(req_id), "status": status,
            "requisition_date": req_date, "approved_date": approved_date,
            "approval_cycle_days": cycle,
            "requester": one_consistent_value("requester"),
            "requesting_department": one_consistent_value("requesting_department") or one_consistent_value("department"),
            "estimated_total_amount": amount,
            "currency": one_consistent_value("currency"),
            "evidence_status": evidence_status,
        })

    result = pd.DataFrame(rows)
    if result.empty:
        return {
            "status": "insufficient_evidence",
            "summary": f"All {ambiguous_ids} requisition identifiers had conflicting recorded statuses; no lifecycle status was selected.",
            "table": pd.DataFrame(columns=columns), "metrics": {"ambiguous_requisition_ids": ambiguous_ids},
        }

    linked = {}
    if isinstance(orders, pd.DataFrame) and {"requisition_id", "po_id"}.issubset(orders.columns):
        po = orders[["requisition_id", "po_id"]].copy()
        po["_req"] = po["requisition_id"].astype("string").str.strip()
        po["_po"] = po["po_id"].astype("string").str.strip()
        po = po[po["_req"].notna() & po["_req"].ne("") & po["_po"].notna() & po["_po"].ne("")]
        linked = po.groupby("_req")["_po"].nunique().to_dict()
    result["linked_purchase_orders"] = result["requisition_id"].map(linked).fillna(0).astype(int)

    counts = result["status"].value_counts().to_dict()
    cycles = result.loc[result["status"] == "approved", "approval_cycle_days"].dropna()
    metrics = {
        "requisitions_assessed": int(len(result)),
        "ambiguous_requisition_ids": int(ambiguous_ids),
        "status_counts": {str(k): int(v) for k, v in counts.items()},
        "approved_with_valid_cycle": int(len(cycles)),
        "mean_approval_cycle_days": float(cycles.mean()) if not cycles.empty else None,
        "median_approval_cycle_days": float(cycles.median()) if not cycles.empty else None,
        "approved_without_linked_po": int(((result["status"] == "approved") & (result["linked_purchase_orders"] == 0)).sum()),
    }
    summary_parts = [f"{len(result)} uniquely identified requisitions assessed"]
    summary_parts.extend(f"{int(v)} {k}" for k, v in sorted(counts.items()))
    if len(cycles):
        summary_parts.append(f"median recorded approval cycle {cycles.median():.1f} days across {len(cycles)} approved requisitions with valid dates")
    if ambiguous_ids:
        summary_parts.append(f"{ambiguous_ids} conflicting requisition IDs excluded")
    summary_parts.append(f"{metrics['approved_without_linked_po']} approved requisitions have no linked PO in the supplied order records; this is workflow visibility, not automatically an exception")
    result = result.reindex(columns=columns)
    return {"status": "success", "summary": "; ".join(summary_parts) + ".", "table": result, "metrics": metrics}
