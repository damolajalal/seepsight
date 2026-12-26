"""Read-only procurement alert centre from explicit findings and action records."""
from __future__ import annotations

import pandas as pd


ACTIVE_FINDING_STATUSES = {"open", "active", "under review", "investigating", "in progress"}
HIGH_SEVERITIES = {"critical", "high"}


def build_procurement_alerts(findings: pd.DataFrame, actions: pd.DataFrame,
                             as_of_date=None) -> dict:
    columns = ["alert_type", "source_reference", "priority", "message",
               "source_status", "due_date", "currency", "recorded_value"]
    alerts = []
    withheld = 0
    if isinstance(findings, pd.DataFrame) and not findings.empty:
        required = {"finding_id", "severity", "status"}
        if required.issubset(findings.columns):
            for _, row in findings.iterrows():
                finding_id = str(row.get("finding_id") or "").strip()
                severity = str(row.get("severity") or "").strip().casefold()
                status = str(row.get("status") or "").strip().casefold().replace("_", " ")
                if not finding_id or not severity or not status:
                    withheld += 1
                    continue
                if severity in HIGH_SEVERITIES and status in ACTIVE_FINDING_STATUSES:
                    alerts.append({"alert_type": "Finding requires review",
                                    "source_reference": finding_id, "priority": severity,
                                    "message": str(row.get("title") or row.get("finding_type") or "Recorded high-severity finding"),
                                    "source_status": status, "due_date": None,
                                    "currency": None, "recorded_value": None})
        else:
            withheld += len(findings)
    if isinstance(actions, pd.DataFrame) and not actions.empty:
        required = {"action_id", "action", "status", "due_date"}
        if required.issubset(actions.columns):
            today = pd.Timestamp(as_of_date).normalize() if as_of_date is not None else pd.Timestamp.now(tz="Africa/Lagos").tz_localize(None).normalize()
            due = pd.to_datetime(actions["due_date"], errors="coerce", utc=True).dt.tz_localize(None).dt.normalize()
            statuses = actions["status"].astype("string").str.strip().str.casefold().str.replace("_", " ", regex=False)
            ids = actions["action_id"].astype("string").str.strip()
            valid = ids.notna() & ids.ne("") & actions["action"].notna() & due.notna()
            valid &= statuses.isin({"open", "in progress", "blocked"})
            overdue = valid & (due < today)
            withheld += int((~valid).sum())
            for index in actions.index[overdue]:
                row = actions.loc[index]
                alerts.append({"alert_type": "Management action overdue",
                                "source_reference": str(row["action_id"]).strip(),
                                "priority": "high" if statuses.loc[index] == "blocked" else "medium",
                                "message": str(row["action"]).strip(),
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
    return {"summary": summary, "table": result,
            "metrics": {"alerts": int(len(result)), "finding_alerts": int((result["alert_type"] == "Finding requires review").sum()) if not result.empty else 0,
                        "overdue_action_alerts": int((result["alert_type"] == "Management action overdue").sum()) if not result.empty else 0,
                        "withheld": withheld}}


def format_procurement_alerts(result: dict) -> str:
    parts = [str(result.get("summary") or "Procurement alert centre unavailable.")]
    table = result.get("table")
    if isinstance(table, pd.DataFrame) and not table.empty:
        parts.append("Alerts requiring review:")
        for _, row in table.head(25).iterrows():
            parts.append(f"- [{row['priority']}] {row['alert_type']} — {row['source_reference']}: {row['message']}")
    return "\\n".join(parts)
