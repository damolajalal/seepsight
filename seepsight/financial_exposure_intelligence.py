"""Evidence-grounded potential financial exposure aggregation.

Only one explicitly recorded amount is used per finding. This is not confirmed
loss, payable value, or a realised financial outcome.
"""
from __future__ import annotations

import pandas as pd


AMOUNT_FIELDS = ("potential_exposure", "exposure", "leakage")


def analyse_financial_exposure(findings: pd.DataFrame) -> dict:
    columns = ["currency", "potential_exposure", "findings_with_recorded_exposure",
               "findings_without_recorded_exposure", "withheld_rows"]
    empty = pd.DataFrame(columns=columns)
    if not isinstance(findings, pd.DataFrame) or findings.empty:
        return {"summary": "No findings are available for potential exposure analysis; no financial exposure is assumed.",
                "table": empty, "metrics": {"findings": 0, "valued_findings": 0, "unvalued_findings": 0, "withheld": 0}}
    if "finding_id" not in findings.columns:
        return {"summary": "Potential exposure analysis withheld: finding_id is required to prevent duplicate counting.",
                "table": empty, "metrics": {"findings": 0, "valued_findings": 0, "unvalued_findings": 0, "withheld": len(findings)}}
    amount_field = next((field for field in AMOUNT_FIELDS if field in findings.columns), None)
    if amount_field is None or "currency" not in findings.columns:
        return {"summary": "Potential exposure analysis withheld: no explicit exposure field and currency are both available.",
                "table": empty, "metrics": {"findings": int(findings["finding_id"].nunique()),
                                             "valued_findings": 0, "unvalued_findings": int(len(findings)),
                                             "withheld": int(len(findings))}}
    frame = findings.copy()
    frame["finding_id"] = frame["finding_id"].astype("string").str.strip()
    frame["currency"] = frame["currency"].astype("string").str.strip().str.upper()
    frame[amount_field] = pd.to_numeric(frame[amount_field], errors="coerce")
    valid_id = frame["finding_id"].notna() & frame["finding_id"].ne("")
    duplicates = frame["finding_id"].duplicated(keep=False) & valid_id
    withheld = int(duplicates.sum() + (~valid_id).sum())
    frame = frame.loc[valid_id & ~duplicates].copy()
    frame["_amount"] = frame[amount_field]
    invalid_amount = frame["_amount"].notna() & ((frame["_amount"] < 0) | ~frame["_amount"].map(lambda value: pd.isna(value) or value != float("inf") and value != float("-inf")))
    # Explicitly reject non-finite amounts; missing amounts remain unvalued, not zero.
    finite = frame["_amount"].map(lambda value: pd.isna(value) or (float("-inf") < float(value) < float("inf")))
    bad = frame["_amount"].notna() & (~finite | (frame["_amount"] < 0))
    withheld += int(bad.sum())
    frame = frame.loc[~bad].copy()
    valued = frame["_amount"].notna() & frame["currency"].notna() & frame["currency"].ne("")
    missing_currency = frame["_amount"].notna() & ~valued
    withheld += int(missing_currency.sum())
    valued_frame = frame.loc[valued]
    unvalued_count = int((~valued).sum())
    rows = []
    for currency, group in valued_frame.groupby("currency"):
        rows.append({"currency": currency, "potential_exposure": float(group["_amount"].sum()),
                     "findings_with_recorded_exposure": int(group["finding_id"].nunique()),
                     "findings_without_recorded_exposure": 0, "withheld_rows": 0})
    result = pd.DataFrame(rows, columns=columns)
    summary = (f"Potential exposure analysis: {int(len(frame))} uniquely identified findings; "
               f"{int(valued.sum())} have a recorded amount and currency, {unvalued_count} do not; "
               f"{withheld} rows were withheld.")
    summary += " Amounts are potential exposure for review, not confirmed loss. Values are grouped by recorded currency without FX conversion; findings without a recorded amount are not treated as zero exposure."
    return {"summary": summary, "table": result,
            "metrics": {"findings": int(len(frame)), "valued_findings": int(valued.sum()),
                        "unvalued_findings": unvalued_count, "withheld": withheld}}


def format_financial_exposure_intelligence(result: dict) -> str:
    parts = [str(result.get("summary") or "Potential exposure analysis unavailable.")]
    table = result.get("table")
    if isinstance(table, pd.DataFrame) and not table.empty:
        parts.append("Recorded potential exposure by currency:")
        for _, row in table.iterrows():
            parts.append(f"- {row['currency']}: {row['potential_exposure']} across {row['findings_with_recorded_exposure']} findings.")
    return "\\n".join(parts)
