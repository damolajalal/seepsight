"""Read-only procurement alert centre from explicit findings and action records."""
from __future__ import annotations

import pandas as pd


ACTIVE_FINDING_STATUSES = {"open", "active", "under review", "investigating", "in progress"}
HIGH_SEVERITIES = {"critical", "high"}


def _first_nonblank_text(*values, fallback: str) -> str:
    for value in values:
        if value is None or pd.isna(value):
            continue
        text = str(value).strip()
        if text:
            return text
    return fallback


def build_procurement_alerts(findings: pd.DataFrame, actions: pd.DataFrame,
                             as_of_date=None) -> dict:
    columns = ["alert_type", "source_reference", "priority", "message",
               "source_status", "due_date", "currency", "recorded_value"]
    alerts = []
    withheld = 0
    invalid_as_of_date = False
    unassessed_actions = 0
    if isinstance(findings, pd.DataFrame) and not findings.empty:
        required = {"finding_id", "severity", "status"}
        if required.issubset(findings.columns):
            # Reset arbitrary source indexes so duplicate labels cannot make
            # row-level lookups return multiple records during alert creation.
            source = findings.copy().reset_index(drop=True)
            ids = source["finding_id"].astype("string").str.strip()
            severity_values = source["severity"].astype("string").str.strip().str.casefold()
            status_values = source["status"].astype("string").str.strip().str.casefold().str.replace("_", " ", regex=False)
            base_valid = ids.notna() & ids.ne("") & severity_values.notna() & severity_values.ne("")
            base_valid &= status_values.notna() & status_values.ne("")
            duplicate_ids = ids.duplicated(keep=False) & ids.notna() & ids.ne("")
            withheld += int((~base_valid).sum() + (base_valid & duplicate_ids).sum())
            usable = source.loc[base_valid & ~duplicate_ids].copy()
            for index, row in usable.iterrows():
                finding_id = str(ids.loc[index])
                severity = str(severity_values.loc[index])
                status = str(status_values.loc[index])
                if severity in HIGH_SEVERITIES and status in ACTIVE_FINDING_STATUSES:
                    alerts.append({"alert_type": "Finding requires review",
                                    "source_reference": finding_id, "priority": severity,
                                    "message": _first_nonblank_text(row.get("title"), row.get("finding_type"),
                                                                    fallback="Recorded high-severity finding"),
                                    "source_status": status, "due_date": None,
                                    "currency": None, "recorded_value": None})
        else:
            withheld += len(findings)
    if isinstance(actions, pd.DataFrame) and not actions.empty:
        required = {"action_id", "action", "status", "due_date"}
        if required.issubset(actions.columns):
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
                    # Never substitute the system date for an invalid explicit
                    # date; doing so could create false overdue alerts.
                    today = None
                    invalid_as_of_date = True
            # As with findings, use a positional index independent of source
            # labels; concatenated exports can legitimately repeat index values.
            action_source = actions.copy().reset_index(drop=True)
            due = pd.to_datetime(action_source["due_date"], errors="coerce", utc=True).dt.tz_convert("Africa/Lagos").dt.tz_localize(None).dt.normalize()
            statuses = action_source["status"].astype("string").str.strip().str.casefold().str.replace("_", " ", regex=False)
            action_text = action_source["action"].astype("string").str.strip()
            ids = action_source["action_id"].astype("string").str.strip()
            base_valid = ids.notna() & ids.ne("") & action_text.notna() & action_text.ne("") & due.notna()
            base_valid &= statuses.isin({"open", "in progress", "blocked"})
            duplicate_ids = ids.duplicated(keep=False) & ids.notna() & ids.ne("")
            valid = base_valid & ~duplicate_ids
            if today is None:
                overdue = pd.Series(False, index=action_source.index)
                unassessed_actions = int(valid.sum())
            else:
                overdue = valid & (due < today)
            withheld += int((~base_valid).sum() + (base_valid & duplicate_ids).sum())
            for index in action_source.index[overdue]:
                row = action_source.loc[index]
                alerts.append({"alert_type": "Management action overdue",
                                "source_reference": str(row["action_id"]).strip(),
                                "priority": "high" if statuses.loc[index] == "blocked" else "medium",
                                "message": str(action_text.loc[index]),
                                "source_status": str(statuses.loc[index]),
                                "due_date": due.loc[index], "currency": None, "recorded_value": None})
        else:
            withheld += len(actions)
    result = pd.DataFrame(alerts, columns=columns)
    if not result.empty:
        result = result.drop_duplicates(["alert_type", "source_reference"]).sort_values(
            ["priority", "due_date"], ascending=[True, True], na_position="last"
        )
    summary = (f"Procurement alert centre contains {len(result)} recorded review alerts; "
               f"{withheld} source rows were withheld or lacked required alert fields.")
    summary += " Alerts are review prompts based on explicit source status and due dates, not proof of loss, misconduct or control failure. No notifications or workflow changes are sent."
    if invalid_as_of_date:
        summary += f" The supplied as-of date was invalid, so overdue status was not assessed for {unassessed_actions} otherwise valid active actions; no current date was substituted."
    return {"summary": summary, "table": result,
            "metrics": {"alerts": int(len(result)), "finding_alerts": int((result["alert_type"] == "Finding requires review").sum()) if not result.empty else 0,
                        "overdue_action_alerts": int((result["alert_type"] == "Management action overdue").sum()) if not result.empty else 0,
                        "withheld": withheld, "invalid_as_of_date": int(invalid_as_of_date),
                        "unassessed_actions": unassessed_actions}}


def format_procurement_alerts(result: dict) -> str:
    parts = [str(result.get("summary") or "Procurement alert centre unavailable.")]
    table = result.get("table")
    if isinstance(table, pd.DataFrame) and not table.empty:
        parts.append("Alerts requiring review:")
        for _, row in table.head(25).iterrows():
            parts.append(f"- [{row['priority']}] {row['alert_type']} — {row['source_reference']}: {row['message']}")
    return "\n".join(parts)
