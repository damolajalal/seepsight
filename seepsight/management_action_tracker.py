"""Read-only management action tracking from an explicit company action register."""
from __future__ import annotations

import pandas as pd


REQUIRED = ("action_id", "action", "status")
VALID_STATUSES = {"open", "in progress", "blocked", "completed", "cancelled"}


def track_management_actions(actions: pd.DataFrame, as_of_date=None) -> dict:
    columns = ["action_id", "finding_id", "action", "owner", "due_date", "status",
               "overdue", "days_overdue", "due_date_status"]
    empty = pd.DataFrame(columns=columns)
    if not isinstance(actions, pd.DataFrame) or actions.empty:
        return {"summary": "No management action register is available; action progress cannot be assessed.",
                "table": empty, "metrics": {"total": 0, "open": 0, "in_progress": 0,
                                             "blocked": 0, "completed": 0, "cancelled": 0, "overdue": 0, "withheld": 0, "invalid_due_dates": 0, "invalid_as_of_date": 0}}
    missing = [field for field in REQUIRED if field not in actions.columns]
    if missing:
        return {"summary": "Management action tracking withheld: required fields are missing (" + ", ".join(missing) + ").",
                "table": empty, "metrics": {"total": 0, "open": 0, "in_progress": 0,
                                             "blocked": 0, "completed": 0, "cancelled": 0, "overdue": 0,
                                             "withheld": int(len(actions)), "invalid_due_dates": 0, "invalid_as_of_date": 0}}
    # Normalise to a positional index; imported/concatenated tables may
    # contain repeated labels that make boolean row selection ambiguous.
    frame = actions.copy().reset_index(drop=True)
    frame["action_id"] = frame["action_id"].astype("string").str.strip()
    frame["action"] = frame["action"].astype("string").str.strip()
    frame["status"] = frame["status"].astype("string").str.strip().str.casefold().str.replace("_", " ", regex=False)
    valid = frame["action_id"].notna() & frame["action_id"].ne("")
    valid &= frame["action"].notna() & frame["action"].ne("")
    valid &= frame["status"].isin(VALID_STATUSES)
    duplicate = frame["action_id"].duplicated(keep=False)
    withheld = int((~valid).sum() + (valid & duplicate).sum())
    frame = frame.loc[valid & ~duplicate].copy()
    invalid_as_of_date = False
    if as_of_date is None:
        today = pd.Timestamp.now(tz="Africa/Lagos").tz_localize(None).normalize()
    else:
        try:
            today = pd.Timestamp(as_of_date)
            if pd.isna(today):
                raise ValueError("Missing as-of date")
            if today.tzinfo is not None:
                today = today.tz_convert("Africa/Lagos").tz_localize(None)
            today = today.normalize()
        except (TypeError, ValueError, OverflowError):
            # Never substitute the machine date when a caller supplied an
            # invalid date; that could create false overdue classifications.
            today = None
            invalid_as_of_date = True
    raw_due = frame["due_date"].copy() if "due_date" in frame.columns else pd.Series(pd.NA, index=frame.index)
    raw_due_text = raw_due.astype("string").str.strip()
    missing_due = raw_due.isna() | raw_due_text.eq("").fillna(False)
    parsed_due = pd.to_datetime(raw_due, errors="coerce", utc=True)
    # Compare calendar dates in the app's operating timezone; mixed-offset inputs stay parseable.
    parsed_due = parsed_due.dt.tz_convert("Africa/Lagos").dt.tz_localize(None).dt.normalize()
    invalid_due = ~missing_due & parsed_due.isna()
    closed = frame["status"].isin(["completed", "cancelled"])
    has_due = parsed_due.notna()
    overdue = (has_due & (parsed_due < today) & ~closed
               if today is not None else pd.Series(False, index=frame.index))
    frame["finding_id"] = frame["finding_id"] if "finding_id" in frame.columns else None
    frame["owner"] = frame["owner"] if "owner" in frame.columns else None
    frame["due_date"] = parsed_due
    frame["overdue"] = overdue.astype(bool)
    frame["days_overdue"] = ((today - parsed_due).dt.days.where(overdue)
                             if today is not None else pd.Series(pd.NA, index=frame.index))
    frame["due_date_status"] = "No recorded due date"
    frame.loc[invalid_due, "due_date_status"] = "Invalid recorded due date"
    if invalid_as_of_date:
        frame.loc[has_due, "due_date_status"] = "Unable to assess: invalid as-of date"
    else:
        frame.loc[has_due, "due_date_status"] = "Not overdue"
    frame.loc[overdue, "due_date_status"] = "Overdue"
    result = frame.reindex(columns=columns).sort_values(["overdue", "due_date"], ascending=[False, True], na_position="last")
    counts = result["status"].value_counts().to_dict()
    summary = (f"Management action register: {len(result)} valid actions; "
               f"{int(counts.get('open', 0))} open, {int(counts.get('in progress', 0))} in progress, "
               f"{int(counts.get('blocked', 0))} blocked, {int(counts.get('completed', 0))} completed, "
               f"{int(overdue.sum())} overdue; {withheld} rows withheld.")
    invalid_due_count = int(invalid_due.sum())
    summary += f" {invalid_due_count} non-empty due-date values could not be parsed and were not used to assess overdue status. Overdue uses only explicit valid due dates and excludes completed or cancelled actions. "
    if invalid_as_of_date:
        summary += "The supplied as-of date was invalid, so overdue status was not assessed; no current date was substituted. "
    summary += "This tracker reports recorded status; it does not verify that actions were performed or create/assign tasks."
    return {"summary": summary, "table": result, "metrics": {
        "total": int(len(result)), "open": int(counts.get("open", 0)),
        "in_progress": int(counts.get("in progress", 0)), "blocked": int(counts.get("blocked", 0)),
        "completed": int(counts.get("completed", 0)), "cancelled": int(counts.get("cancelled", 0)),
        "overdue": int(overdue.sum()), "withheld": withheld,
        "invalid_due_dates": invalid_due_count,
        "invalid_as_of_date": int(invalid_as_of_date),
    }}


def format_management_action_tracker(result: dict) -> str:
    parts = [str(result.get("summary") or "Management action tracker unavailable.")]
    table = result.get("table")
    if isinstance(table, pd.DataFrame) and not table.empty:
        parts.append("Recorded actions (first 20):")
        for _, row in table.head(20).iterrows():
            owner = str(row["owner"]) if pd.notna(row["owner"]) else "Owner not recorded"
            due = str(row["due_date"].date()) if pd.notna(row["due_date"]) else str(row["due_date_status"])
            parts.append(f"- {row['action_id']} [{row['status']}]: {row['action']} — {owner}; {due}.")
    return "\n".join(parts)
