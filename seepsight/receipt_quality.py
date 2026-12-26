"""Goods receipt quality intelligence using explicit inspection and quantity evidence."""
from __future__ import annotations

import pandas as pd

from seepsight.control_detectors import detect_rejected_or_poor_quality_receipts


def analyse_receipt_quality(receipts: pd.DataFrame) -> dict:
    """Summarise explicit inspection outcomes; never infer quality from missing status."""
    metrics = {
        "receipts_reviewed": 0, "explicit_rejections": 0, "accepted_statuses": 0,
        "missing_quality_status": 0, "unknown_quality_status": 0,
        "invalid_quantity_rows": 0, "quantity_status_conflicts": 0,
        "recorded_rejected_quantity": 0.0,
    }
    columns = ["receipt_id", "po_id", "supplier_id", "product_id", "quality_status",
               "accepted_qty", "rejected_qty", "review_reason", "evidence"]
    empty = pd.DataFrame(columns=columns)
    if not isinstance(receipts, pd.DataFrame) or receipts.empty:
        return {"summary": "No goods receipt records are available for quality review.",
                "table": empty, "metrics": metrics}
    metrics["receipts_reviewed"] = int(len(receipts))
    if "quality_status" not in receipts.columns:
        metrics["missing_quality_status"] = int(len(receipts))
        return {"summary": "Receipt quality is inconclusive: explicit inspection quality_status is missing. Quantity fields alone do not establish acceptance or rejection.",
                "table": empty, "metrics": metrics}
    status = receipts["quality_status"].astype("string").str.strip().str.casefold()
    rejected = {"rejected", "poor", "poor quality", "failed", "damaged", "defective", "unsatisfactory", "not accepted"}
    accepted = {"accepted", "passed", "pass", "approved", "good", "satisfactory"}
    metrics["explicit_rejections"] = int(status.isin(rejected).sum())
    metrics["accepted_statuses"] = int(status.isin(accepted).sum())
    metrics["missing_quality_status"] = int((status.isna() | status.eq("")).sum())
    metrics["unknown_quality_status"] = int((~status.isin(rejected | accepted) & status.notna() & status.ne("")).sum())
    accepted_qty_all = pd.to_numeric(receipts.get("accepted_qty", pd.Series(index=receipts.index, dtype="float64")), errors="coerce")
    rejected_qty_all = pd.to_numeric(receipts.get("rejected_qty", pd.Series(index=receipts.index, dtype="float64")), errors="coerce")
    metrics["invalid_quantity_rows"] = int(((accepted_qty_all < 0) | (rejected_qty_all < 0)).sum())
    accepted_conflict = status.isin(accepted) & rejected_qty_all.gt(0)
    rejected_conflict = status.isin(rejected) & rejected_qty_all.eq(0)
    metrics["quantity_status_conflicts"] = int((accepted_conflict | rejected_conflict).sum())
    flagged = detect_rejected_or_poor_quality_receipts(receipts)
    rows = []
    for _, item in flagged.iterrows():
        idx = item["source_row"]
        try:
            source = receipts.loc[int(idx)]
        except (KeyError, TypeError, ValueError):
            source = pd.Series(dtype="object")
        accepted_qty = pd.to_numeric(pd.Series([source.get("accepted_qty")]), errors="coerce").iloc[0]
        rejected_qty = pd.to_numeric(pd.Series([source.get("rejected_qty")]), errors="coerce").iloc[0]
        if pd.notna(rejected_qty) and rejected_qty >= 0:
            metrics["recorded_rejected_quantity"] += float(rejected_qty)
        conflicts = (str(item["quality_status"]).strip().casefold() in rejected
                     and pd.notna(rejected_qty) and rejected_qty == 0)
        rows.append({
            "receipt_id": item["receipt_id"], "po_id": item["po_id"],
            "supplier_id": item["supplier_id"], "product_id": item["product_id"],
            "quality_status": item["quality_status"],
            "accepted_qty": float(accepted_qty) if pd.notna(accepted_qty) else None,
            "rejected_qty": float(rejected_qty) if pd.notna(rejected_qty) else None,
            "review_reason": "Explicit rejected/poor-quality inspection status" + ("; quantity/status conflict requires reconciliation" if conflicts else ""),
            "evidence": item["evidence"],
        })
    metrics["recorded_rejected_quantity"] = round(metrics["recorded_rejected_quantity"], 4)
    table = pd.DataFrame(rows, columns=columns)
    summary = (
        f"Reviewed {metrics['receipts_reviewed']} receipt records: "
        f"{metrics['explicit_rejections']} explicitly rejected/poor-quality, "
        f"{metrics['accepted_statuses']} explicitly accepted, "
        f"{metrics['missing_quality_status']} missing inspection status and "
        f"{metrics['unknown_quality_status']} with unrecognised status. "
        f"Recorded rejected quantity on flagged receipts: {metrics['recorded_rejected_quantity']:g}. "
        f"{metrics['quantity_status_conflicts']} status/quantity conflicts require reconciliation. "
        "These are inspection review signals, not confirmed financial loss or proof that a supplier is at fault."
    )
    return {"summary": summary, "table": table, "metrics": metrics}


def format_receipt_quality(result: dict) -> str:
    return str(result.get("summary") or "Goods receipt quality analysis unavailable.")
