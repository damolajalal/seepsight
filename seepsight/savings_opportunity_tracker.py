"""Track explicitly recorded procurement savings opportunities without treating estimates as realised savings."""
from __future__ import annotations

import math

import pandas as pd


REQUIRED = ("opportunity_id", "title", "status")
VALID = {"identified", "under review", "approved", "in progress", "realised", "rejected", "on hold"}


def track_savings_opportunities(opportunities: pd.DataFrame) -> dict:
    columns = ["opportunity_id", "title", "status", "owner", "currency",
               "potential_value", "realised_value", "target_date", "notes"]
    empty = pd.DataFrame(columns=columns)
    if not isinstance(opportunities, pd.DataFrame) or opportunities.empty:
        return {"summary": "No savings opportunity register is available; no opportunity or savings value is assumed.",
                "table": empty, "value_summary": pd.DataFrame(columns=["currency", "potential_value", "realised_value", "opportunities"]),
                "metrics": {"total": 0, "identified": 0, "under_review": 0, "approved": 0,
                            "in_progress": 0, "realised": 0, "rejected": 0, "on_hold": 0, "withheld": 0,
                            "value_fields_withheld": 0}}
    missing = [field for field in REQUIRED if field not in opportunities.columns]
    if missing:
        return {"summary": "Savings opportunity tracking withheld: required fields are missing (" + ", ".join(missing) + ").",
                "table": empty, "value_summary": pd.DataFrame(columns=["currency", "potential_value", "realised_value", "opportunities"]),
                "metrics": {"total": 0, "identified": 0, "under_review": 0, "approved": 0,
                            "in_progress": 0, "realised": 0, "rejected": 0, "on_hold": 0, "withheld": len(opportunities),
                            "value_fields_withheld": 0}}
    # Source exports can contain repeated index labels; normalise before
    # validation masks and currency aggregation.
    frame = opportunities.copy().reset_index(drop=True)
    for field in ("opportunity_id", "title"):
        frame[field] = frame[field].astype("string").str.strip()
    frame["status"] = frame["status"].astype("string").str.strip().str.casefold().str.replace("_", " ", regex=False)
    valid = frame["opportunity_id"].notna() & frame["opportunity_id"].ne("")
    valid &= frame["title"].notna() & frame["title"].ne("") & frame["status"].isin(VALID)
    duplicate = frame["opportunity_id"].duplicated(keep=False)
    withheld = int((~valid).sum() + (valid & duplicate).sum())
    frame = frame.loc[valid & ~duplicate].copy()
    value_fields_withheld = 0
    for field in ("potential_value", "realised_value"):
        raw = frame[field].copy() if field in frame.columns else pd.Series(pd.NA, index=frame.index)
        numeric = pd.to_numeric(raw, errors="coerce")
        finite = numeric.map(lambda value: pd.isna(value) or math.isfinite(float(value)))
        invalid = raw.notna() & (numeric.isna() | ~finite | (numeric < 0))
        value_fields_withheld += int(invalid.sum())
        frame[field] = numeric.mask(invalid)
    frame["currency"] = frame["currency"].astype("string").str.strip().str.upper() if "currency" in frame.columns else pd.NA
    # Monetary values without an explicit currency are withheld rather than silently grouped.
    no_currency = frame["currency"].isna() | frame["currency"].eq("")
    value_fields_withheld += int(frame.loc[no_currency, ["potential_value", "realised_value"]].notna().sum().sum())
    frame.loc[no_currency, ["potential_value", "realised_value"]] = pd.NA
    frame["owner"] = frame["owner"] if "owner" in frame.columns else None
    frame["target_date"] = frame["target_date"] if "target_date" in frame.columns else None
    frame["notes"] = frame["notes"] if "notes" in frame.columns else None
    result = frame.reindex(columns=columns)
    value_rows = []
    valued = result[result["currency"].notna() & result["currency"].ne("")]
    aggregate_overflow_fields = 0
    for currency, group in valued.groupby("currency"):
        totals = {}
        for field in ("potential_value", "realised_value"):
            amounts = group[field].dropna().astype(float).tolist()
            if not amounts:
                totals[field] = None
                continue
            try:
                total = math.fsum(amounts)
            except OverflowError:
                total = math.inf
            if not math.isfinite(total):
                # Individually finite opportunity values can still overflow
                # when combined. Withhold the affected currency/field total.
                aggregate_overflow_fields += len(amounts)
                totals[field] = None
            else:
                totals[field] = total
        value_rows.append({"currency": currency, **totals, "opportunities": int(len(group))})
    value_summary = pd.DataFrame(value_rows, columns=["currency", "potential_value", "realised_value", "opportunities"])
    value_fields_withheld += aggregate_overflow_fields
    counts = result["status"].value_counts().to_dict()
    summary = (f"Savings opportunity register: {len(result)} valid opportunities; "
               f"{int(counts.get('identified', 0))} identified, {int(counts.get('under review', 0))} under review, "
               f"{int(counts.get('approved', 0))} approved, {int(counts.get('in progress', 0))} in progress, "
               f"{int(counts.get('realised', 0))} marked realised; {withheld} rows withheld.")
    summary += " Potential values are estimates, not confirmed savings. Realised values are shown only when explicitly recorded, grouped by currency with no FX conversion. Invalid, negative, non-finite, currency-unlabelled or overflowing aggregate monetary fields were withheld: " + str(value_fields_withheld) + "."
    return {"summary": summary, "table": result, "value_summary": value_summary,
            "metrics": {"total": int(len(result)), "identified": int(counts.get("identified", 0)),
                        "under_review": int(counts.get("under review", 0)), "approved": int(counts.get("approved", 0)),
                        "in_progress": int(counts.get("in progress", 0)), "realised": int(counts.get("realised", 0)),
                        "rejected": int(counts.get("rejected", 0)), "on_hold": int(counts.get("on hold", 0)),
                        "withheld": withheld, "value_fields_withheld": value_fields_withheld}}


def format_savings_opportunity_tracker(result: dict) -> str:
    parts = [str(result.get("summary") or "Savings opportunity tracker unavailable.")]
    values = result.get("value_summary")
    if isinstance(values, pd.DataFrame) and not values.empty:
        parts.append("Recorded opportunity values by currency:")
        for _, row in values.iterrows():
            potential = "not recorded" if pd.isna(row["potential_value"]) else str(row["potential_value"])
            realised = "not recorded" if pd.isna(row["realised_value"]) else str(row["realised_value"])
            parts.append(f"- {row['currency']}: potential estimate {potential}; explicitly realised {realised}.")
    return "\n".join(parts)
