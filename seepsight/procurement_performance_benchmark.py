"""Like-for-like internal procurement performance comparisons.

This module never labels internal peer statistics as industry benchmarks.
Comparable cohorts require matching entity type, metric, unit and period.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


REQUIRED_COLUMNS = ("entity_id", "entity_type", "metric_name", "metric_value", "unit", "period")


def benchmark_procurement_performance(metrics: pd.DataFrame, minimum_peers: int = 3) -> dict:
    columns = ["entity_type", "metric_name", "unit", "period", "entity_id",
               "metric_value", "peer_count", "peer_median", "peer_25th_percentile",
               "peer_75th_percentile", "percentile_rank", "comparison_status"]
    empty = pd.DataFrame(columns=columns)
    if isinstance(minimum_peers, bool) or not isinstance(minimum_peers, int) or minimum_peers < 3:
        return {"summary": "Performance benchmarking withheld: minimum_peers must be an integer of at least 3.",
                "table": empty, "metrics": {"comparisons": 0, "withheld": 0}}
    if not isinstance(metrics, pd.DataFrame) or metrics.empty:
        return {"summary": "No company performance metric records were supplied; no comparison can be assessed.",
                "table": empty, "metrics": {"comparisons": 0, "withheld": 0}}
    missing = [name for name in REQUIRED_COLUMNS if name not in metrics.columns]
    if missing:
        return {"summary": "Performance benchmarking withheld: required fields are missing (" + ", ".join(missing) + ").",
                "table": empty, "metrics": {"comparisons": 0, "withheld": len(metrics)}}
    frame = metrics.loc[:, REQUIRED_COLUMNS].copy()
    for field in ("entity_id", "entity_type", "metric_name", "unit", "period"):
        frame[field] = frame[field].astype("string").str.strip()
    frame["metric_value"] = pd.to_numeric(frame["metric_value"], errors="coerce")
    valid = frame[list(("entity_id", "entity_type", "metric_name", "unit", "period"))].notna().all(axis=1)
    valid &= frame[list(("entity_id", "entity_type", "metric_name", "unit", "period"))].apply(
        lambda col: col.ne("").fillna(False)).all(axis=1)
    valid &= frame["metric_value"].notna() & np.isfinite(frame["metric_value"])
    rejected = int((~valid).sum())
    frame = frame.loc[valid].copy()
    if frame.empty:
        return {"summary": f"No valid metric rows were available; {rejected} rows were withheld.",
                "table": empty, "metrics": {"comparisons": 0, "withheld": rejected}}
    cohort = ["entity_type", "metric_name", "unit", "period"]
    duplicate = frame.duplicated(cohort + ["entity_id"], keep=False)
    rejected += int(duplicate.sum())
    frame = frame.loc[~duplicate].copy()
    rows = []
    for keys, group in frame.groupby(cohort, dropna=False, sort=True):
        if group["entity_id"].nunique() < max(3, int(minimum_peers)):
            rejected += len(group)
            continue
        values = group["metric_value"].astype(float)
        median = float(values.median())
        p25 = float(values.quantile(0.25))
        p75 = float(values.quantile(0.75))
        ranks = values.rank(method="average", pct=True) * 100
        for index, row in group.iterrows():
            rows.append({"entity_type": keys[0], "metric_name": keys[1], "unit": keys[2],
                         "period": keys[3], "entity_id": row["entity_id"],
                         "metric_value": float(row["metric_value"]), "peer_count": int(len(group)),
                         "peer_median": median, "peer_25th_percentile": p25,
                         "peer_75th_percentile": p75, "percentile_rank": round(float(ranks.loc[index]), 1),
                         "comparison_status": "Internal like-for-like comparison"})
    result = pd.DataFrame(rows, columns=columns)
    summary = (f"Produced {len(result)} entity comparisons across {result[['metric_name', 'unit', 'period']].drop_duplicates().shape[0]} "
               f"comparable internal metric cohorts; {rejected} rows were withheld for invalid, duplicate or undersized cohorts."
               if not result.empty else
               f"No comparable peer cohorts met the minimum group size; {rejected} rows were withheld.")
    summary += " These are internal descriptive comparisons, not industry benchmarks, performance ratings or causal findings. Higher or lower values are not labelled better without an explicit metric direction."
    return {"summary": summary, "table": result,
            "metrics": {"comparisons": int(len(result)),
                        "cohorts": int(result[["metric_name", "unit", "period"]].drop_duplicates().shape[0]) if not result.empty else 0,
                        "withheld": rejected}}


def format_procurement_performance_benchmark(result: dict) -> str:
    return str(result.get("summary") or "Procurement performance benchmarking unavailable.")
