"""Stage-separated procurement cycle-time analysis with evidence coverage."""
from __future__ import annotations

import pandas as pd


_STAGE_SPECS = {
    "requisition_to_approval": {
        "table": "requisitions",
        "id": ("requisition_id", "requisition_no", "request_id"),
        "start": ("requisition_date", "request_date", "submitted_date"),
        "end": ("approved_date", "approval_date", "approved_at"),
    },
    "approval_processing": {
        "table": "approvals",
        "id": ("po_id", "requisition_id", "request_id"),
        "start": ("approval_requested_at", "sent_on", "approval_submitted_at"),
        "end": ("approval_completed_at", "completed_on", "approved_at"),
    },
    "purchase_order_to_receipt": {
        "table": "orders",
        "id": ("po_id", "purchase_order_id", "order_id"),
        "start": ("po_date", "purchase_order_date", "order_date"),
        "end": ("receipt_date", "received_date", "goods_received_date"),
    },
    "invoice_to_payment": {
        "table": "invoices",
        "id": ("invoice_id", "invoice_no", "invoice_number"),
        "start": ("invoice_date", "invoice_received_date"),
        "end": ("payment_date", "paid_date", "payment_completed_date"),
    },
}


def _first_column(frame, candidates):
    return next((name for name in candidates if name in frame.columns), None)


def analyse_procurement_cycles(tables: dict) -> dict:
    """Calculate stage durations independently; no assumed service-level target."""
    rows = []
    stage_metrics = {}
    for stage, spec in _STAGE_SPECS.items():
        frame = tables.get(spec["table"]) if isinstance(tables, dict) else None
        metrics = {
            "records": 0, "valid_durations": 0, "missing_dates": 0,
            "negative_chronology": 0, "ambiguous_ids": 0,
            "mean_days": None, "median_days": None, "p90_days": None,
        }
        if not isinstance(frame, pd.DataFrame) or frame.empty:
            stage_metrics[stage] = metrics
            continue
        start_col = _first_column(frame, spec["start"])
        end_col = _first_column(frame, spec["end"])
        id_col = _first_column(frame, spec["id"])
        if not start_col or not end_col:
            metrics["missing_dates"] = int(len(frame))
            stage_metrics[stage] = metrics
            continue

        work = frame.copy()
        work["_start"] = pd.to_datetime(work[start_col], errors="coerce")
        work["_end"] = pd.to_datetime(work[end_col], errors="coerce")
        if id_col:
            work["_record_id"] = work[id_col].astype("string").str.strip()
            missing_id = work["_record_id"].isna() | work["_record_id"].eq("")
            metrics["missing_dates"] += int(missing_id.sum())
            work = work.loc[~missing_id].copy()
            if stage == "approval_processing" and "approval_level" in work.columns:
                work["_record_id"] = work["_record_id"] + "::" + work["approval_level"].astype("string").fillna("").str.strip()
            for record_id, group in work.groupby("_record_id", sort=False):
                pairs = group[["_start", "_end"]].drop_duplicates()
                if len(pairs) > 1:
                    metrics["ambiguous_ids"] += 1
                    continue
                pair = pairs.iloc[0]
                metrics["records"] += 1
                if pd.isna(pair["_start"]) or pd.isna(pair["_end"]):
                    metrics["missing_dates"] += 1
                    continue
                days = (pair["_end"] - pair["_start"]).total_seconds() / 86400
                if days < 0:
                    metrics["negative_chronology"] += 1
                    continue
                metrics["valid_durations"] += 1
                rows.append({
                    "stage": stage, "record_id": str(record_id),
                    "start_date": str(pair["_start"].date()),
                    "end_date": str(pair["_end"].date()),
                    "duration_days": float(days),
                })
        else:
            for idx, record in work.iterrows():
                metrics["records"] += 1
                if pd.isna(record["_start"]) or pd.isna(record["_end"]):
                    metrics["missing_dates"] += 1
                    continue
                days = (record["_end"] - record["_start"]).total_seconds() / 86400
                if days < 0:
                    metrics["negative_chronology"] += 1
                    continue
                metrics["valid_durations"] += 1
                rows.append({
                    "stage": stage, "record_id": str(idx),
                    "start_date": str(record["_start"].date()),
                    "end_date": str(record["_end"].date()),
                    "duration_days": float(days),
                })

        durations = [item["duration_days"] for item in rows if item["stage"] == stage]
        if durations:
            series = pd.Series(durations, dtype="float64")
            metrics["mean_days"] = round(float(series.mean()), 2)
            metrics["median_days"] = round(float(series.median()), 2)
            metrics["p90_days"] = round(float(series.quantile(0.9)), 2)
        stage_metrics[stage] = metrics

    table = pd.DataFrame(rows, columns=[
        "stage", "record_id", "start_date", "end_date", "duration_days",
    ])
    total_valid = sum(item["valid_durations"] for item in stage_metrics.values())
    total_missing = sum(item["missing_dates"] for item in stage_metrics.values())
    total_negative = sum(item["negative_chronology"] for item in stage_metrics.values())
    total_ambiguous = sum(item["ambiguous_ids"] for item in stage_metrics.values())
    summary = (
        f"Calculated {total_valid} valid durations across {len(_STAGE_SPECS)} separate procurement stages. "
        f"{total_missing} records lacked complete date evidence, {total_negative} had end dates before start dates, "
        f"and {total_ambiguous} identifiers had conflicting date pairs. "
        "Stage durations are not combined into a single end-to-end average, and no SLA breach is inferred without a configured target."
    )
    return {
        "summary": summary,
        "table": table,
        "metrics": {"stages": stage_metrics, "valid_durations": total_valid,
                    "missing_dates": total_missing, "negative_chronology": total_negative,
                    "ambiguous_ids": total_ambiguous},
    }


def format_procurement_cycles(result: dict) -> str:
    metrics = result.get("metrics", {})
    stages = metrics.get("stages", {})
    details = []
    for stage, values in stages.items():
        if values.get("valid_durations"):
            details.append(
                f"{stage}: {values['valid_durations']} measured, "
                f"median {values['median_days']} days, mean {values['mean_days']} days"
            )
    return str(result.get("summary") or "Procurement cycle analysis unavailable.") + (
        (" Stage results: " + "; ".join(details) + ".") if details else ""
    )
