from datetime import date

import pandas as pd
import streamlit as st

from seepsight import plain, ui, workspace

w = workspace.current()
f = w.get("findings")
if not isinstance(f, pd.DataFrame):
    f = pd.DataFrame()

ui.page_header("Cases and actions", "Who is looking into each issue, and what has happened so far.")
cs = workspace.cases()
rows = []
for _, row in f.iterrows():
    finding_id = row.get("finding_id")
    case = cs.get(finding_id, {"status": "Open", "owner": "", "history": []})
    severity = str(row.get("severity", "Low"))
    priority = ui.SEV_LABEL.get(severity, "Review")
    history = case.get("history") or []
    due_date = case.get("due_date") or ""
    overdue = bool(
        due_date
        and case.get("status") != "Resolved"
        and due_date < date.today().isoformat()
    )
    rows.append({
        "Finding ID": str(finding_id or ""),
        "Issue": plain.title(row),
        "Supplier": row.get("supplier", row.get("entity", "Not recorded")),
        "Commodity": row.get("product", "Not recorded"),
        "Potential exposure": row.get("exposure", row.get("leakage", None)),
        "Priority": priority,
        "Status": case.get("status", "Open"),
        "Assigned to": case.get("owner") or "Nobody yet",
        "Target date": due_date or "Not set",
        "Overdue": "Yes" if overdue else "No",
        "Resolution outcome": case.get("resolution_outcome") or "Not recorded",
        "Last update": history[-1] if history else "No activity yet",
    })

df = pd.DataFrame(rows)
if df.empty:
    st.success("There are no issues to follow up.")
    st.stop()

columns = st.columns(4)
for column, status in zip(columns[:3], ["Open", "Investigating", "Resolved"]):
    column.metric(status, int((df["Status"] == status).sum()))
columns[3].metric("Overdue", int((df["Overdue"] == "Yes").sum()))

pick = st.multiselect(
    "Show",
    ["Open", "Investigating", "Resolved"],
    default=["Open", "Investigating", "Resolved"],
)
visible = df[df["Status"].isin(pick)].copy()
st.dataframe(visible.drop(columns=["Finding ID"]), hide_index=True, width="stretch")
st.markdown("### Open an investigation")
for _, item in visible.iterrows():
    label = f"{item['Issue']} · {item['Supplier']} · {item['Finding ID']}"
    if st.button(label, key=f"open_case_finding_{item['Finding ID']}"):
        st.session_state["selected"] = item["Finding ID"]
        st.switch_page("pages/findings.py")
st.caption(
    "Each investigation remains linked to its original finding and supporting evidence. "
    "Open the finding to update ownership, status, target date, notes and resolution history."
)
