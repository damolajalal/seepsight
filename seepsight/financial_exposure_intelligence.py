"""Evidence-grounded potential financial exposure aggregation.

Only one explicitly recorded amount is used per finding. This is not confirmed
loss, payable value, or a realised financial outcome.
"""
from __future__ import annotations

import math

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
    amount_fields = [field for field in AMOUNT_FIELDS if field in findings.columns]
    if not amount_fields or "currency" not in findings.columns:
        return {"summary": "Potential exposure analysis withheld: no explicit exposure field and currency are both available.",
                "table": empty, "metrics": {"findings": int(findings["finding_id"].nunique()),
                                             "valued_findings": 0, "unvalued_findings": int(len(findings)),
                                             "withheld": int(len(findings))}}
    # Concatenated source tables may reuse index labels; normalise before
    # combining amount aliases and applying row-level validation masks.
    frame = findings.copy().reset_index(drop=True)
    frame["finding_id"] = frame["finding_id"].astype("string").str.strip()
    frame["currency"] = frame["currency"].astype("string").str.strip().str.upper()
    raw_amount = frame[amount_fields[0]].copy()
    for field in amount_fields[1:]:
        raw_amount = raw_amount.combine_first(frame[field])
    frame["_parsed_amount"] = pd.to_numeric(raw_amount, errors="coerce")
    valid_id = frame["finding_id"].notna() & frame["finding_id"].ne("")
    duplicates = frame["finding_id"].duplicated(keep=False) & valid_id
    withheld = int(duplicates.sum() + (~valid_id).sum())
    frame = frame.loc[valid_id & ~duplicates].copy()
    raw_amount = raw_amount.loc[frame.index]
    frame["_amount"] = frame["_parsed_amount"]
    invalid_numeric = raw_amount.notna() & frame["_amount"].isna()
    finite = frame["_amount"].map(lambda value: pd.isna(value) or (float("-inf") < float(value) < float("inf")))
    bad = invalid_numeric | (frame["_amount"].notna() & (~finite | (frame["_amount"] < 0)))
    withheld += int(bad.sum())
    frame = frame.loc[~bad].copy()
    valued = frame["_amount"].notna() & frame["currency"].notna() & frame["currency"].ne("")
    missing_currency = frame["_amount"].notna() & ~valued
    withheld += int(missing_currency.sum())
    valued_frame = frame.loc[valued]
    unvalued_count = int(frame["_amount"].isna().sum())
    rows = []
    valued_findings = 0
    for currency, group in valued_frame.groupby("currency"):
        total = float(group["_amount"].sum())
        if not math.isfinite(total):
            # Individually finite values can still overflow when aggregated.
            # Withhold the whole currency group rather than publish infinity.
            group_size = int(len(group))
            withheld += group_size
            rows.append({"currency": currency, "potential_exposure": None,
                         "findings_with_recorded_exposure": 0,
                         "findings_without_recorded_exposure": 0, "withheld_rows": group_size})
            continue
        group_count = int(group["finding_id"].nunique())
        valued_findings += group_count
        rows.append({"currency": currency, "potential_exposure": total,
                     "findings_with_recorded_exposure": group_count,
                     "findings_without_recorded_exposure": 0, "withheld_rows": 0})
    result = pd.DataFrame(rows, columns=columns)
    summary = (f"Potential exposure analysis: {int(len(frame))} uniquely identified findings; "
               f"{valued_findings} have a recorded amount and currency, {unvalued_count} do not; "
               f"{withheld} rows were withheld.")
    summary += " Amounts are potential exposure for review, not confirmed loss. Values are grouped by recorded currency without FX conversion; findings without a recorded amount are not treated as zero exposure. Currency groups whose aggregate exceeds the finite numeric range are withheld."
    return {"summary": summary, "table": result,
            "metrics": {"findings": int(len(frame)), "valued_findings": valued_findings,
                        "unvalued_findings": unvalued_count, "withheld": withheld}}


def format_financial_exposure_intelligence(result: dict) -> str:
    parts = [str(result.get("summary") or "Potential exposure analysis unavailable.")]
    table = result.get("table")
    if isinstance(table, pd.DataFrame) and not table.empty:
        parts.append("Recorded potential exposure by currency:")
        for _, row in table.iterrows():
            parts.append(f"- {row['currency']}: {row['potential_exposure']} across {row['findings_with_recorded_exposure']} findings.")
    return "\n".join(parts)
