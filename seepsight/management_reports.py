"""Deterministic, evidence-grounded management reporting for procurement workspaces."""
import math

import pandas as pd


def _frame(workspace, name):
    value = workspace.get(name)
    if not isinstance(value, pd.DataFrame):
        supplemental = workspace.get("supplemental_tables")
        value = supplemental.get(name) if isinstance(supplemental, dict) else None
    return value.copy() if isinstance(value, pd.DataFrame) else pd.DataFrame()


def _text(value):
    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        return ""
    return str(value).strip()


def _finite_positive(series):
    values = pd.to_numeric(series, errors="coerce")
    return values.map(lambda value: float(value) if pd.notna(value) and math.isfinite(float(value)) and float(value) > 0 else 0.0)


def generate_management_report(workspace, title="Procurement management report"):
    """Build a report solely from saved workspace tables; unavailable data stays explicit."""
    if not isinstance(workspace, dict):
        workspace = {}
    findings = _frame(workspace, "findings")
    evidence = _frame(workspace, "evidence")
    monthly = _frame(workspace, "monthly")
    supplier_month = _frame(workspace, "supplier_month")
    report = {
        "title": _text(title) or "Procurement management report",
        "currency": _text(workspace.get("cur")),
        "sections": [],
        "metrics": {},
        "evidence_references": [],
        "limitations": [
            "This report reflects the saved analysis tables supplied to the report engine.",
            "Potential exposure is an investigation amount, not confirmed loss, recovered cash or realised savings.",
            "Missing or unrecorded information is not treated as zero or as evidence that controls passed.",
        ],
    }

    if findings.empty:
        report["sections"].append({
            "name": "Findings overview",
            "status": "unavailable",
            "summary": "No populated findings table is available in this workspace.",
            "items": [],
        })
        report["metrics"]["finding_count"] = None
    else:
        if "finding_id" in findings.columns:
            has_id = findings["finding_id"].map(_text).ne("")
            identified = findings[has_id].drop_duplicates(subset=["finding_id"])
            unidentified = findings[~has_id]
            unique = pd.concat([identified, unidentified], ignore_index=True, sort=False)
            finding_count = int(len(unique))
        else:
            unique = findings
            finding_count = int(len(findings))
        report["metrics"]["finding_count"] = finding_count
        severity_col = "severity" if "severity" in unique.columns else None
        severity_counts = {}
        if severity_col:
            severity_counts = {
                str(key): int(value)
                for key, value in unique[severity_col].fillna("Unrated").astype(str).value_counts().items()
            }
        report["metrics"]["severity_counts"] = severity_counts
        exposure_col = "identified_exposure" if "identified_exposure" in unique.columns else None
        exposure_values = _finite_positive(unique[exposure_col]) if exposure_col else pd.Series(dtype=float)
        exposure_total = float(exposure_values.sum()) if exposure_col and exposure_values.gt(0).any() else None
        report["metrics"]["potential_exposure"] = exposure_total
        report["sections"].append({
            "name": "Findings overview",
            "status": "available",
            "summary": f"{finding_count} distinct finding record(s) are present in the saved findings table.",
            "items": [
                {"finding_id": _text(row.get("finding_id")),
                 "finding_type": _text(row.get("finding_type")) or "Unclassified",
                 "severity": _text(row.get("severity")) or "Unrated",
                 "potential_exposure": (
                     float(_finite_positive(pd.Series([row.get("identified_exposure")])).iloc[0])
                     if "identified_exposure" in unique.columns else None
                 )}
                for _, row in unique.head(100).iterrows()
            ],
        })
        report["sections"].append({
            "name": "Financial exposure",
            "status": "available" if exposure_col else "unavailable",
            "summary": (
                f"Recorded potential exposure totals {exposure_total:,.2f}."
                if exposure_total is not None
                else "No positive, finite identified_exposure amount is recorded; financial exposure is not quantified."
            ),
            "items": [],
        })

    if evidence.empty:
        report["sections"].append({
            "name": "Supporting evidence",
            "status": "unavailable",
            "summary": "No populated evidence table is available; transaction-level corroboration cannot be summarised.",
            "items": [],
        })
    else:
        ids = []
        for column in ("finding_id", "po_id", "order_id", "invoice_id", "invoice_number", "receipt_id", "grn_id", "supplier_id"):
            if column in evidence.columns:
                ids.extend(_text(value) for value in evidence[column].tolist() if _text(value))
        refs = list(dict.fromkeys(ids))[:100]
        report["evidence_references"] = refs
        report["metrics"]["evidence_rows"] = int(len(evidence))
        report["sections"].append({
            "name": "Supporting evidence",
            "status": "available",
            "summary": f"{len(evidence)} evidence row(s) are available. {len(refs)} distinct exact identifiers are listed (capped at 100).",
            "items": refs,
        })

    if monthly.empty:
        report["sections"].append({
            "name": "Spend trend",
            "status": "unavailable",
            "summary": "No populated monthly analysis table is available; a spend trend cannot be established.",
            "items": [],
        })
    else:
        spend_col = next((col for col in ("spend", "total_spend", "purchasing_spend", "amount") if col in monthly.columns), None)
        date_col = next((col for col in ("po_month", "month", "period", "month_start", "date") if col in monthly.columns), None)
        if not spend_col or not date_col:
            summary = "The monthly table is missing a recognised date or spend field; a dated trend is unavailable."
            status = "unavailable"
            items = []
        else:
            trend = monthly[[date_col, spend_col]].copy()
            trend[spend_col] = pd.to_numeric(trend[spend_col], errors="coerce")
            trend["_date"] = pd.to_datetime(trend[date_col], errors="coerce")
            trend = trend.dropna(subset=["_date", spend_col]).sort_values("_date")
            trend = trend.groupby("_date", as_index=False)[spend_col].sum()
            items = [{"period": row["_date"].strftime("%Y-%m"), "spend": float(row[spend_col])}
                     for _, row in trend.iterrows()]
            summary = f"Spend values are available for {len(items)} dated period(s)." if items else "No valid dated spend values were found."
            status = "available" if items else "unavailable"
        report["sections"].append({"name": "Spend trend", "status": status, "summary": summary, "items": items})

    if supplier_month.empty:
        report["sections"].append({
            "name": "Supplier performance",
            "status": "unavailable",
            "summary": "No populated supplier-month table is available; supplier performance is not assessed in this report.",
            "items": [],
        })
    else:
        report["metrics"]["supplier_month_rows"] = int(len(supplier_month))
        report["sections"].append({
            "name": "Supplier performance",
            "status": "available",
            "summary": f"{len(supplier_month)} supplier-period record(s) are available. This is not necessarily a complete supplier history.",
            "items": [],
        })
    return report


def format_management_report(report):
    if not isinstance(report, dict):
        return "Management report unavailable: report data is invalid."
    lines = ["# " + (_text(report.get("title")) or "Procurement management report")]
    metrics = report.get("metrics") or {}
    lines.append("## Executive snapshot")
    if metrics.get("finding_count") is None:
        lines.append("- Findings count: unavailable.")
    else:
        lines.append(f"- Distinct findings: {metrics['finding_count']}.")
    if metrics.get("potential_exposure") is None:
        lines.append("- Potential financial exposure: not quantified.")
    else:
        currency = _text(report.get("currency"))
        amount = f"{metrics['potential_exposure']:,.2f}"
        lines.append(f"- Potential financial exposure: {currency + ' ' if currency else ''}{amount} (not confirmed loss).")
    if metrics.get("evidence_rows") is not None:
        lines.append(f"- Supporting evidence rows: {metrics['evidence_rows']}.")
    for section in report.get("sections", []):
        lines.extend(["", "## " + _text(section.get("name")), _text(section.get("summary"))])
        if section.get("status") == "unavailable":
            lines.append("Status: unavailable from the saved data.")
        if section.get("name") == "Findings overview":
            for item in section.get("items", [])[:20]:
                lines.append(
                    f"- {_text(item.get('finding_id')) or 'ID unavailable'} | "
                    f"{_text(item.get('finding_type'))} | {_text(item.get('severity'))}"
                )
                if item.get("potential_exposure") is not None:
                    lines.append(f"  Potential exposure: {item['potential_exposure']:,.2f}.")
        elif section.get("name") == "Supporting evidence" and section.get("items"):
            lines.append("Exact source identifiers: " + ", ".join(section["items"][:30]))
        elif section.get("name") == "Spend trend":
            for item in section.get("items", [])[-12:]:
                lines.append(f"- {item['period']}: {item['spend']:,.2f}")
    lines.extend(["", "## Reporting limitations"])
    lines.extend("- " + _text(item) for item in report.get("limitations", []))
    return "\n".join(lines)
