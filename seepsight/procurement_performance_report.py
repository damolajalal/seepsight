"""Descriptive procurement performance reports from explicit KPI observations."""
from __future__ import annotations

import math

import numpy as np
import pandas as pd


REQUIRED = ("metric_name", "metric_value", "unit", "period")


def build_procurement_performance_report(metrics: pd.DataFrame, period=None) -> dict:
    columns = ["period", "metric_name", "unit", "observations", "entities",
               "mean", "median", "minimum", "maximum", "data_quality"]
    empty = pd.DataFrame(columns=columns)
    if not isinstance(metrics, pd.DataFrame) or metrics.empty:
        return {"summary": "No procurement performance metric observations are available for reporting.",
                "table": empty, "metrics": {"metric_groups": 0, "observations": 0, "withheld": 0}}
    missing = [field for field in REQUIRED if field not in metrics.columns]
    if missing:
        return {"summary": "Performance report withheld: required fields are missing (" + ", ".join(missing) + ").",
                "table": empty, "metrics": {"metric_groups": 0, "observations": 0, "withheld": len(metrics)}}
    # Imported KPI exports may preserve repeated row labels; use positional
    # rows for deterministic validation and grouping.
    frame = metrics.copy().reset_index(drop=True)
    for field in ("metric_name", "unit", "period"):
        frame[field] = frame[field].astype("string").str.strip()
    frame["metric_value"] = pd.to_numeric(frame["metric_value"], errors="coerce")
    valid = frame[["metric_name", "unit", "period"]].notna().all(axis=1)
    valid &= frame[["metric_name", "unit", "period"]].apply(lambda col: col.ne("").fillna(False)).all(axis=1)
    valid &= frame["metric_value"].notna() & np.isfinite(frame["metric_value"])
    withheld = int((~valid).sum())
    frame = frame.loc[valid].copy()
    if period is not None:
        frame = frame[frame["period"] == str(period).strip()]
    if frame.empty:
        return {"summary": "No valid observations match the requested reporting period; no KPI values were inferred.",
                "table": empty, "metrics": {"metric_groups": 0, "observations": 0, "withheld": withheld}}
    group_columns = ["period", "metric_name", "unit"]
    def stable_mean(values):
        recorded = [float(value) for value in values]
        scale = max((abs(value) for value in recorded), default=0.0)
        if scale == 0:
            return 0.0
        return scale * (math.fsum(value / scale for value in recorded) / len(recorded))

    rows = []
    for keys, group in frame.groupby(group_columns, sort=True, dropna=False):
        rows.append({"period": keys[0], "metric_name": keys[1], "unit": keys[2],
                     "observations": int(len(group)),
                     "entities": int(group["entity_id"].nunique()) if "entity_id" in group.columns else None,
                     "mean": round(stable_mean(group["metric_value"]), 3),
                     "median": round(float(group["metric_value"].median()), 3),
                     "minimum": float(group["metric_value"].min()),
                     "maximum": float(group["metric_value"].max()),
                     "data_quality": "Descriptive only; source validity not independently audited"})
    report = pd.DataFrame(rows, columns=columns)
    observation_count = int(frame.shape[0])
    summary = (f"Procurement performance report covers {observation_count} valid metric observations "
               f"across {len(report)} metric-period-unit groups; {withheld} rows were withheld.")
    summary += " Values are descriptive summaries of supplied records, not targets, industry benchmarks, causal explanations or proof of operational effectiveness."
    return {"summary": summary, "table": report,
            "metrics": {"metric_groups": int(len(report)), "observations": observation_count,
                        "withheld": withheld}}


def format_procurement_performance_report(result: dict) -> str:
    parts = [str(result.get("summary") or "Procurement performance report unavailable.")]
    table = result.get("table")
    if isinstance(table, pd.DataFrame) and not table.empty:
        parts.append("KPI summaries:")
        for _, row in table.head(25).iterrows():
            parts.append(
                f"- {row['period']} | {row['metric_name']}: median {row['median']} {row['unit']}; "
                f"mean {row['mean']}; range {row['minimum']}–{row['maximum']} "
                f"({row['observations']} observations)."
            )
    return "\n".join(parts)
