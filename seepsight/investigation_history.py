"""Read-only investigation timeline from explicit company history events."""
from __future__ import annotations

import pandas as pd


REQUIRED = ("investigation_id", "finding_id", "event", "event_at")


def build_investigation_history(history: pd.DataFrame, investigation_id=None,
                                finding_id=None) -> dict:
    columns = ["investigation_id", "finding_id", "event_at", "event", "status", "actor"]
    empty = pd.DataFrame(columns=columns)
    if not isinstance(history, pd.DataFrame) or history.empty:
        return {"summary": "No investigation history events are recorded in the available company data.",
                "table": empty, "metrics": {"investigations": 0, "events": 0, "withheld": 0}}
    missing = [field for field in REQUIRED if field not in history.columns]
    if missing:
        return {"summary": "Investigation history withheld: required event fields are missing (" + ", ".join(missing) + ").",
                "table": empty, "metrics": {"investigations": 0, "events": 0, "withheld": len(history)}}
    # Source exports may carry repeated index labels after concatenation;
    # normalise to positional rows before applying validation masks.
    frame = history.copy().reset_index(drop=True)
    for field in ("investigation_id", "finding_id", "event"):
        frame[field] = frame[field].astype("string").str.strip()
    frame["event_at"] = pd.to_datetime(frame["event_at"], errors="coerce", utc=True)
    valid = frame[["investigation_id", "finding_id", "event"]].notna().all(axis=1)
    valid &= frame[["investigation_id", "finding_id", "event"]].apply(
        lambda col: col.ne("").fillna(False)).all(axis=1)
    valid &= frame["event_at"].notna()
    withheld = int((~valid).sum())
    frame = frame.loc[valid].copy()
    if investigation_id is not None:
        frame = frame[frame["investigation_id"] == str(investigation_id).strip()]
    if finding_id is not None:
        frame = frame[frame["finding_id"] == str(finding_id).strip()]
    if frame.empty:
        return {"summary": "No recorded investigation events match the supplied identifiers; no history was inferred.",
                "table": empty, "metrics": {"investigations": 0, "events": 0, "withheld": withheld}}
    frame["status"] = frame["status"] if "status" in frame.columns else None
    frame["actor"] = frame["actor"] if "actor" in frame.columns else None
    result = frame.reindex(columns=columns).sort_values(["event_at", "investigation_id"], ascending=[True, True])
    summary = (f"Investigation history contains {len(result)} recorded events across "
               f"{result['investigation_id'].nunique()} investigations; {withheld} invalid event rows were withheld.")
    summary += " This is a timeline of recorded events only; missing events, actor identity or outcomes are not inferred."
    return {"summary": summary, "table": result,
            "metrics": {"investigations": int(result["investigation_id"].nunique()),
                        "events": int(len(result)), "withheld": withheld}}


def format_investigation_history(result: dict) -> str:
    parts = [str(result.get("summary") or "Investigation history unavailable.")]
    table = result.get("table")
    if isinstance(table, pd.DataFrame) and not table.empty:
        parts.append("Recorded investigation events:")
        for _, row in table.tail(25).iterrows():
            when = row["event_at"].isoformat()
            parts.append(f"- {when} | {row['investigation_id']} | {row['event']}")
    return "\n".join(parts)
