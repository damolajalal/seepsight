"""Evidence-pack assembly from existing finding and evidence records.

The builder preserves source identifiers and explicitly reports missing links.
It does not certify legal, regulatory or audit compliance.
"""
from __future__ import annotations

import pandas as pd


FINDING_FIELDS = ("finding_id", "finding_type", "title", "severity", "status", "description")
EVIDENCE_IDENTIFIERS = ("evidence_id", "record_id", "source_record_id", "po_id",
                        "purchase_order_id", "order_id", "invoice_id", "receipt_id",
                        "supplier_id", "contract_id")


def build_audit_evidence_pack(findings: pd.DataFrame, evidence: pd.DataFrame,
                              finding_ids=None, max_evidence_rows: int = 500) -> dict:
    finding_columns = ["finding_id", "finding_type", "title", "severity", "status", "description"]
    evidence_columns = ["finding_id", "evidence_reference", "source_table", "evidence_type",
                        "source_date", "description"]
    empty_findings = pd.DataFrame(columns=finding_columns)
    empty_evidence = pd.DataFrame(columns=evidence_columns)
    if isinstance(max_evidence_rows, bool) or not isinstance(max_evidence_rows, int) or not 1 <= max_evidence_rows <= 5000:
        raise ValueError("max_evidence_rows must be an integer between 1 and 5000.")
    if not isinstance(findings, pd.DataFrame) or findings.empty or "finding_id" not in findings.columns:
        return {"status": "insufficient_evidence", "summary": "Evidence pack not assembled: no findings with explicit finding IDs are available.",
                "findings": empty_findings, "evidence": empty_evidence,
                "gaps": pd.DataFrame(columns=["finding_id", "gap"]),
                "metrics": {"findings": 0, "linked_evidence_rows": 0, "findings_without_evidence": 0}}
    selected = findings.copy()
    selected["finding_id"] = selected["finding_id"].astype("string").str.strip()
    selected = selected[selected["finding_id"].notna() & selected["finding_id"].ne("")]
    if finding_ids is not None:
        values = [finding_ids] if isinstance(finding_ids, str) else finding_ids
        wanted = {str(value).strip() for value in values if str(value).strip()}
        selected = selected[selected["finding_id"].isin(wanted)]
    if selected.empty:
        return {"status": "insufficient_evidence", "summary": "No selected findings with valid source IDs were found.",
                "findings": empty_findings, "evidence": empty_evidence,
                "gaps": pd.DataFrame(columns=["finding_id", "gap"]),
                "metrics": {"findings": 0, "linked_evidence_rows": 0, "findings_without_evidence": 0}}
    available_finding_fields = [field for field in finding_columns if field in selected.columns]
    finding_register = selected[available_finding_fields].copy()
    for field in finding_columns:
        if field not in finding_register.columns:
            finding_register[field] = None
    finding_register = finding_register[finding_columns].drop_duplicates("finding_id")
    evidence_rows = []
    gaps = []
    evidence_valid = isinstance(evidence, pd.DataFrame) and not evidence.empty and "finding_id" in evidence.columns
    matched_count = 0
    if evidence_valid:
        evidence = evidence.copy()
        evidence["finding_id"] = evidence["finding_id"].astype("string").str.strip()
        identifier_fields = [field for field in EVIDENCE_IDENTIFIERS if field in evidence.columns]
        matched_evidence = evidence[evidence["finding_id"].isin(finding_register["finding_id"])]
        matched_count = len(matched_evidence)
        for _, row in matched_evidence.head(max(1, int(max_evidence_rows))).iterrows():
            reference = next((row.get(field) for field in identifier_fields
                              if pd.notna(row.get(field)) and str(row.get(field)).strip()), None)
            if reference is None:
                continue
            evidence_rows.append({
                "finding_id": str(row["finding_id"]), "evidence_reference": str(reference).strip(),
                "source_table": row.get("source_table") if "source_table" in evidence.columns else None,
                "evidence_type": row.get("evidence_type") if "evidence_type" in evidence.columns else None,
                "source_date": row.get("source_date") if "source_date" in evidence.columns else (
                    row.get("date") if "date" in evidence.columns else None),
                "description": row.get("description") if "description" in evidence.columns else None,
            })
    evidence_register = pd.DataFrame(evidence_rows, columns=evidence_columns)
    linked_ids = set(evidence_register["finding_id"].astype(str)) if not evidence_register.empty else set()
    for finding_id in finding_register["finding_id"].astype(str):
        if finding_id not in linked_ids:
            gaps.append({"finding_id": finding_id,
                         "gap": "No linked evidence row with an explicit source-record identifier was available."})
    gap_table = pd.DataFrame(gaps, columns=["finding_id", "gap"])
    linked_count = int(len(evidence_register))
    no_evidence = int(len(gap_table))
    status = "success" if linked_count and not no_evidence else ("partial" if linked_count else "insufficient_evidence")
    summary = (f"Evidence pack assembled for {len(finding_register)} findings with {linked_count} linked evidence rows; "
               f"{no_evidence} findings have evidence gaps. "
               "Evidence-row count is not a count of unique purchase orders.")
    summary += " This is a source-linked working pack, not an audit opinion or compliance certification. Verify original records and retention requirements before formal submission."
    return {"status": status, "summary": summary, "findings": finding_register,
            "evidence": evidence_register, "gaps": gap_table,
            "metrics": {"findings": int(len(finding_register)), "linked_evidence_rows": linked_count,
                        "findings_without_evidence": no_evidence,
                        "evidence_rows_truncated": bool(evidence_valid and matched_count > max_evidence_rows)}}


def format_audit_evidence_pack(result: dict) -> str:
    parts = [str(result.get("summary") or "Audit evidence pack unavailable.")]
    evidence = result.get("evidence")
    if isinstance(evidence, pd.DataFrame) and not evidence.empty:
        parts.append("Linked source evidence (first 15 rows):")
        for _, row in evidence.head(15).iterrows():
            parts.append(
                "- Finding " + str(row.get("finding_id")) + ": "
                + str(row.get("evidence_reference"))
                + ((" (" + str(row.get("source_table")) + ")") if pd.notna(row.get("source_table")) else "")
            )
    gaps = result.get("gaps")
    if isinstance(gaps, pd.DataFrame) and not gaps.empty:
        parts.append("Evidence gaps:")
        for _, row in gaps.head(15).iterrows():
            parts.append("- " + str(row.get("finding_id")) + ": " + str(row.get("gap")))
    if isinstance(evidence, pd.DataFrame) and len(evidence) > 15:
        parts.append(f"Showing 15 of {len(evidence)} linked evidence rows; the pack retains the configured row limit.")
    return "\\n".join(parts)
