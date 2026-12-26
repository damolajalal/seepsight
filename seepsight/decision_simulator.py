"""Deterministic procurement decision scenarios from explicit user/company inputs."""
from __future__ import annotations

import pandas as pd


def simulate_procurement_decisions(scenarios: pd.DataFrame) -> dict:
    """Compare named alternatives to an explicit baseline; never invent scenario inputs."""
    metrics = {"scenarios_reviewed": 0, "comparable_scenarios": 0,
               "incomparable_scenarios": 0, "invalid_scenarios": 0}
    columns = ["scenario", "product_id", "currency", "unit", "quantity",
               "unit_price", "estimated_total", "baseline_total",
               "difference_vs_baseline", "lead_time_days", "comparison_status",
               "assumptions"]
    empty = pd.DataFrame(columns=columns)
    required = {"scenario", "product_id", "quantity", "unit_price", "currency", "unit"}
    if not isinstance(scenarios, pd.DataFrame) or scenarios.empty:
        return {"summary": "Decision simulation requires an explicit baseline and at least one named alternative.", "table": empty, "metrics": metrics}
    if not required.issubset(scenarios.columns):
        missing = ", ".join(sorted(required - set(scenarios.columns)))
        return {"summary": f"Decision simulation is inconclusive; required scenario fields are missing: {missing}.", "table": empty, "metrics": metrics}
    frame = scenarios.copy()
    for col in ("scenario", "product_id", "currency", "unit"):
        frame[f"_{col}"] = frame[col].astype("string").str.strip()
    frame["_quantity"] = pd.to_numeric(frame["quantity"], errors="coerce")
    frame["_price"] = pd.to_numeric(frame["unit_price"], errors="coerce")
    frame["_lead"] = pd.to_numeric(frame["lead_time_days"], errors="coerce") if "lead_time_days" in frame else float("nan")
    valid = (
        frame["_scenario"].notna() & frame["_scenario"].ne("") &
        frame["_product_id"].notna() & frame["_product_id"].ne("") &
        frame["_currency"].notna() & frame["_currency"].ne("") &
        frame["_unit"].notna() & frame["_unit"].ne("") &
        frame["_quantity"].notna() & (frame["_quantity"] >= 0) &
        frame["_price"].notna() & (frame["_price"] >= 0)
    )
    metrics["invalid_scenarios"] = int((~valid).sum())
    frame = frame[valid].copy()
    metrics["scenarios_reviewed"] = int(len(frame))
    if frame.empty:
        return {"summary": "No valid, fully specified scenario rows are available for comparison.", "table": empty, "metrics": metrics}
    frame["_total"] = frame["_quantity"] * frame["_price"]
    rows = []
    for product_id, group in frame.groupby("_product_id", sort=False):
        baseline_rows = group[group["_scenario"].str.casefold().eq("baseline")]
        if len(baseline_rows) != 1:
            metrics["incomparable_scenarios"] += max(1, len(group) - 1)
            continue
        baseline = baseline_rows.iloc[0]
        for _, item in group.iterrows():
            if item.name == baseline.name:
                continue
            comparable = (
                item["_currency"].casefold() == baseline["_currency"].casefold()
                and item["_unit"].casefold() == baseline["_unit"].casefold()
            )
            if comparable:
                metrics["comparable_scenarios"] += 1
                baseline_total = float(baseline["_total"])
                total = float(item["_total"])
                difference = round(total - baseline_total, 4)
                status = "Comparable estimate"
            else:
                metrics["incomparable_scenarios"] += 1
                baseline_total = total = difference = None
                status = "Not comparable: currency or unit differs"
            lead = float(item["_lead"]) if pd.notna(item["_lead"]) and item["_lead"] >= 0 else None
            rows.append({
                "scenario": str(item["_scenario"]), "product_id": str(product_id),
                "currency": str(item["_currency"]), "unit": str(item["_unit"]),
                "quantity": float(item["_quantity"]), "unit_price": float(item["_price"]),
                "estimated_total": round(total, 4) if total is not None else None,
                "baseline_total": round(baseline_total, 4) if baseline_total is not None else None,
                "difference_vs_baseline": difference, "lead_time_days": lead,
                "comparison_status": status,
                "assumptions": "Scenario values are explicit inputs, not forecasts or commitments. Cost comparison requires matching currency and unit; lead time is shown only when recorded.",
            })
    table = pd.DataFrame(rows, columns=columns)
    summary = (
        f"Reviewed {metrics['scenarios_reviewed']} valid scenario rows: "
        f"{metrics['comparable_scenarios']} alternatives are cost-comparable with an explicit baseline; "
        f"{metrics['incomparable_scenarios']} lack a unique baseline or have incompatible currency/unit. "
        "Differences are scenario estimates, not confirmed savings, budgets or supplier commitments."
    )
    return {"summary": summary, "table": table, "metrics": metrics}


def format_procurement_decisions(result: dict) -> str:
    return str(result.get("summary") or "Procurement decision simulation unavailable.")
