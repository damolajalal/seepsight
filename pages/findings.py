from datetime import datetime

import altair as alt
import pandas as pd
import streamlit as st

from seepsight import hybrid_ai, plain, ui, workspace
from seepsight.dashboard_metrics import build_exposure_breakdown
from seepsight.finding_signals import (
    add_finding_signal_class, classify_finding_signal, prioritise_findings,
)

w = workspace.current()
cur = w.get("cur", "NGN")
f = w.get("findings")
if not isinstance(f, pd.DataFrame):
    f = pd.DataFrame()
f = prioritise_findings(f)
evidence_frame = w.get("evidence")
if not isinstance(evidence_frame, pd.DataFrame):
    evidence_frame = pd.DataFrame()
ui.page_header("Findings", "Grouped procurement issues, with affected orders and supporting evidence.")

if w.get("demo_mode"):
    with st.expander("Additional demo control checks", expanded=False):
        control_results = w.get("demo_control_results") or {}
            st.caption(
            "These 14 supplemental checks run against the bundled synthetic procurement tables. "
            "They demonstrate additional review workflows; they are not presented as proof of loss "
            "or as enabled detectors for every customer upload."
        )
        control_summary = pd.DataFrame([
            {
                "Control check": label,
                "Review candidates": len(frame) if isinstance(frame, pd.DataFrame) else 0,
                "Sample result": (
                    "Review candidates found"
                    if isinstance(frame, pd.DataFrame) and not frame.empty
                    else "No candidate in this sample"
                ),
            }
            for label, frame in control_results.items()
        ])
        if not control_summary.empty:
            st.dataframe(control_summary, hide_index=True, use_container_width=True)
            for label, frame in control_results.items():
                count = len(frame) if isinstance(frame, pd.DataFrame) else 0
                with st.expander(f"{label} · {count} review candidate(s)"):
                    if isinstance(frame, pd.DataFrame) and not frame.empty:
                        st.dataframe(frame, hide_index=True, use_container_width=True)
                    else:
                        st.caption(
                            "No matching candidate was found in this illustrative sample. "
                            "This is not a conclusion that the control is risk-free."
                        )

# ---------------------------------------------------------
# Findings analytics: visual summaries live on this page.
# ---------------------------------------------------------
findings_chart = add_finding_signal_class(f)
currency = cur or "NGN"
demo_workspace = bool(w.get("demo_mode"))

st.markdown('<div class="sp-section-kicker">Signal overview</div>', unsafe_allow_html=True)
st.markdown("### Findings at a glance")
st.caption(
    "Each issue groups the same procurement problem across the company; it can include many purchase orders and suppliers. "
    "A detected discrepancy is a recorded mismatch; a suspected risk pattern is a signal that needs investigation. "
    "Neither label proves intent or wrongdoing. Potential exposure is an amount to investigate, not a confirmed loss."
)
if not findings_chart.empty and "signal_class" in findings_chart.columns:
    signal_counts = (
        findings_chart["signal_class"].value_counts(dropna=False)
        .rename_axis("Signal classification").reset_index(name="Issue groups")
    )
    st.markdown("**What kind of signal was detected?**")
    st.dataframe(signal_counts, hide_index=True, use_container_width=True)
if findings_chart.empty:
    st.info("There are no saved findings to visualise. Review detector coverage below before treating this as a clear result.")
else:
    chart_left, chart_right = st.columns(2, gap="large")
    with chart_left:
        st.markdown("**Findings by issue type**")
        if "finding_type" in findings_chart.columns:
            issue_counts = findings_chart["finding_type"].fillna("Unclassified").value_counts()
            st.bar_chart(issue_counts, height=260, horizontal=True)
        else:
            st.caption(f"{ui.evidence_status_message('unavailable', 'Issue-type information')}")

    with chart_right:
        st.markdown("**Findings by priority**")
        if "severity" in findings_chart.columns:
            priority_counts = (
                findings_chart["severity"].fillna("Unclassified").astype(str)
                .value_counts().rename_axis("severity").reset_index(name="findings")
            )
            severity_order = ["High", "Medium", "Low", "Unclassified"]
            priority_counts["severity"] = pd.Categorical(
                priority_counts["severity"], categories=severity_order, ordered=True
            )
            priority_counts = priority_counts.sort_values("severity")
            severity_chart = alt.Chart(priority_counts).mark_bar(cornerRadiusEnd=4).encode(
                x=alt.X("findings:Q", title="Number of issue groups"),
                y=alt.Y("severity:N", sort=severity_order, title=None),
                color=alt.Color(
                    "severity:N",
                    scale=alt.Scale(
                        domain=["High", "Medium", "Low", "Unclassified"],
                        range=["#C94B45", "#D18A58", "#47796B", "#8A9299"],
                    ),
                    legend=None,
                ),
                tooltip=["severity:N", "findings:Q"],
            ).properties(height=230)
            st.altair_chart(severity_chart, use_container_width=True)
            st.caption("Red = high risk · Amber = medium · Green = low. Severity is a review priority, not proof of wrongdoing.")
        else:
            st.caption(f"{ui.evidence_status_message('unavailable', 'Priority information')}")

    # Trend chart: count unique affected purchase orders by their actual PO month.
    # A PO linked to several issue groups is counted once within its month.
    date_column = next((column for column in ("po_date", "first_seen", "last_seen")
                        if column in evidence_frame.columns), None)
    if date_column and "po_id" in evidence_frame.columns:
        trend_data = evidence_frame[["po_id", date_column]].copy()
        trend_data[date_column] = pd.to_datetime(trend_data[date_column], errors="coerce")
        trend_data["po_id"] = trend_data["po_id"].astype(str).str.strip()
        trend_data = trend_data.dropna(subset=[date_column])
        trend_data = trend_data[trend_data["po_id"].ne("")]
        if not trend_data.empty:
            # Assign each PO to one canonical month so monthly totals reconcile
            # with the unique affected-transaction KPI, even if evidence rows
            # carry conflicting dates for the same purchase order.
            trend_data = trend_data.sort_values(date_column).drop_duplicates("po_id", keep="first")
            trend_data["month"] = trend_data[date_column].dt.to_period("M").dt.to_timestamp()
            monthly_issues = (
                trend_data.groupby("month")["po_id"].nunique()
                .rename("affected_transactions").reset_index()
            )
            st.markdown("**Affected transactions over time**")
            st.line_chart(
                monthly_issues.set_index("month")[["affected_transactions"]],
                height=250,
                color="#C94B45",
            )
            st.caption("Unique purchase orders linked to findings, grouped by purchase-order month. This is not a count of confirmed losses.")
        else:
            st.caption("A time trend cannot be calculated because the evidence has no valid purchase-order dates.")
    else:
        st.caption("A time trend will appear when the analysis includes purchase-order dates and order IDs.")

    st.markdown('<div class="sp-section-kicker">Financial context</div>', unsafe_allow_html=True)
    exposure_column = (
        "identified_exposure" if "identified_exposure" in findings_chart.columns
        else "leakage" if "leakage" in findings_chart.columns
        else None
    )
    if exposure_column and "finding_type" in findings_chart.columns:
        exposure_chart = findings_chart[["finding_type", exposure_column]].copy()
        exposure_chart[exposure_column] = pd.to_numeric(
            exposure_chart[exposure_column], errors="coerce"
        ).fillna(0)
        # Only positive recorded amounts contribute to potential exposure.
        exposure_chart[exposure_column] = exposure_chart[exposure_column].clip(lower=0)
        exposure_by_type = exposure_chart.groupby("finding_type")[exposure_column].sum()
        if exposure_by_type.sum() > 0:
            st.markdown("**Potential exposure by issue type**")
            st.bar_chart(exposure_by_type.sort_values(ascending=False), height=260)
            st.caption("Illustrative demo amounts; verify supporting transactions before treating them as losses." if demo_workspace else f"Amounts shown in {currency}; verify supporting transactions before treating them as losses.")
        else:
            st.caption(
                "No positive, evidence-supported potential exposure amounts were recorded. "
                "This does not mean the findings are harmless or that no financial impact exists."
            )
        exposure_breakdown, exposure_summary = build_exposure_breakdown(findings_chart)
        if not exposure_breakdown.empty:
            st.markdown("**Why some findings show no potential exposure**")
            st.dataframe(
                exposure_breakdown,
                hide_index=True,
                use_container_width=True,
                column_config={
                    "potential_exposure": st.column_config.NumberColumn(
                        "Potential exposure" if demo_workspace else f"Potential exposure ({currency})", format="localized"
                    )
                },
            )
            st.caption(
                f"{exposure_summary['groups_without_positive_exposure']:,} issue group(s) "
                "have no positive recorded exposure amount. Some are control or data-quality "
                "signals; others may need additional price, quantity, currency or receipt evidence "
                "before a defensible amount can be calculated. Values for review are not added "
                "to potential exposure."
            )
    else:
        st.caption("Potential exposure by issue type is unavailable because no supported exposure field was recorded.")

    exposure = w.get("exposure")
    if isinstance(exposure, pd.DataFrame) and {"supplier", "total"}.issubset(exposure.columns):
        supplier_chart = exposure[["supplier", "total"]].copy()
        supplier_chart["total"] = pd.to_numeric(supplier_chart["total"], errors="coerce")
        supplier_chart = supplier_chart.dropna(subset=["total"]).sort_values("total", ascending=False).head(10)
        if not supplier_chart.empty:
            st.markdown("**Potential exposure by supplier**")
            st.bar_chart(supplier_chart.set_index("supplier"), height=280, horizontal=True)
            st.caption("Leading suppliers by recorded potential exposure; these amounts require review.")

    st.markdown('<div class="sp-section-kicker">Supplier performance</div>', unsafe_allow_html=True)
    supplier_month = w.get("supplier_month")
    required_trend_columns = {"supplier", "po_month", "avg_days_late", "fill_rate"}
    if isinstance(supplier_month, pd.DataFrame) and required_trend_columns.issubset(supplier_month.columns):
        supplier_names = sorted(supplier_month["supplier"].dropna().astype(str).unique())
        if supplier_names:
            st.markdown("**Supplier delivery performance signals**")
            selected_supplier = st.selectbox(
                "Supplier delivery trend",
                supplier_names,
                key="findings_supplier_trend",
            )
            trend = supplier_month[supplier_month["supplier"].astype(str) == selected_supplier].copy()
            trend["avg_days_late"] = pd.to_numeric(trend["avg_days_late"], errors="coerce")
            trend["fill_rate"] = pd.to_numeric(trend["fill_rate"], errors="coerce")
            trend = trend.sort_values("po_month").set_index("po_month")
            trend_left, trend_right = st.columns(2, gap="large")
            with trend_left:
                st.markdown("Average days late")
                if trend["avg_days_late"].notna().any():
                    st.line_chart(trend[["avg_days_late"]], height=220)
                else:
                    st.caption(f"{ui.evidence_status_message('unavailable', 'Average delivery delay')}")
            with trend_right:
                st.markdown("Share of ordered goods received")
                if trend["fill_rate"].notna().any():
                    st.line_chart(trend[["fill_rate"]], height=220)
                else:
                    st.caption(f"{ui.evidence_status_message('unavailable', 'Delivery fill-rate data')}")

st.divider()
st.markdown('<div class="sp-section-kicker">Detector coverage and next actions</div>', unsafe_allow_html=True)
# Always show coverage, including when some controls found issues. A positive
# finding from one control must not hide other controls that could not run.
run_log = w.get("log", {}) or {}
detector_status = run_log.get("detectors", {}) or {}
skipped = {
    name: status for name, status in detector_status.items()
    if str(status).lower() != "ready"
}

if not detector_status:
    st.warning(
        "Detector coverage was not recorded for this analysis. "
        "Do not treat the results as a complete review."
    )
else:
    ready_count = len(detector_status) - len(skipped)
    total_checks = len(detector_status)
    st.caption(
        f"Control coverage: {ready_count} of {total_checks} recorded checks ready; "
        f"{len(skipped)} skipped or incomplete."
    )
    st.caption(
        "Ready means the required fields are mapped. It does not guarantee every source "
        "row is complete or that a control can detect issues outside the supplied records."
    )
    if skipped:
        st.warning(
            f"{len(skipped)} procurement check(s) could not run with the available data. "
            "The findings below are not a complete review of all recorded controls."
        )
    elif len(f) == 0:
        st.info(
            "The recorded checks completed without identifying a qualifying discrepancy. "
            "This does not rule out issues outside the available data."
        )
    with st.expander("View procurement control coverage", expanded=bool(skipped)):
        for name, status in detector_status.items():
            marker = "Ready" if str(status).lower() == "ready" else "Needs data"
            st.write(f"- **{name}:** {marker} — {status}")

if len(f) == 0:
    st.page_link("pages/connect.py", label="Review data and run checks again",
                 icon=":material/database_upload:")
    st.stop()

ids = list(f["finding_id"])
want = st.session_state.pop("selected", None)
if want in ids:
    st.session_state["pick_issue"] = want
if st.session_state.get("pick_issue") not in ids:
    st.session_state["pick_issue"] = ids[0]
fid = st.selectbox("Choose an issue to review", ids, key="pick_issue",
                   format_func=lambda i: f"{plain.title(f[f['finding_id'] == i].iloc[0])}")
r = f[f["finding_id"] == fid].iloc[0]
ev = (
    evidence_frame[evidence_frame["finding_id"] == fid].copy()
    if "finding_id" in evidence_frame.columns
    else pd.DataFrame()
)
case = workspace.cases().setdefault(fid, {"status": "Open", "owner": "", "note": "", "due_date": "", "resolution_outcome": "", "history": []})

st.markdown(f"## {plain.title(r)}")
severity = str(r.get("severity", "Low"))
severity_label = ui.SEV_LABEL.get(severity, "Review")
severity_kind = ui.SEV_KIND.get(severity, "blue")
case_status = str(case.get("status", "Open"))
case_kind = ui.STATUS_KIND.get(case_status, "blue")
st.markdown(
    f"{ui.chip(severity_label, severity_kind)} &nbsp; "
    f"{ui.chip(case_status, case_kind)}",
    unsafe_allow_html=True,
)
signal_class = classify_finding_signal(r.get("finding_type"))
signal_explanations = {
    "Detected discrepancy": "Recorded values conflict with a transaction, receipt, contract or control rule; verify the source documents before acting.",
    "Suspected risk pattern": "A statistical, duplicate or supplier-trend signal that needs investigation; it is not confirmation of misconduct.",
    "Data-quality exception": "Source records are missing or inconsistent, limiting confidence in the procurement record.",
    "Unclassified signal": "This finding type has not yet been assigned a signal class; do not infer its meaning from the label alone.",
}
st.caption(f"Signal classification: {signal_class}. {signal_explanations[signal_class]}")

st.markdown("#### What we found")
st.write(plain.what_we_found(r, ev, cur))
st.markdown("#### Why it matters")
st.write(
    plain.WHY.get(
        r["finding_type"],
        "The supplied procurement records contain a pattern that warrants verification. "
        "Review the affected transactions and source documents before drawing a conclusion.",
    )
    + " This is a possible problem to check, not a confirmed loss."
)

st.markdown("#### Records supporting this finding")
cols = [
    column for column in plain.EVIDENCE_COLUMNS.get(r["finding_type"], [])
    if column in ev.columns
]
if not cols and not ev.empty:
    # New detector families may not yet have a bespoke display schema.
    # Prefer recognisable procurement evidence fields; fall back to available
    # source columns rather than crashing or hiding the evidence entirely.
    preferred_evidence_columns = [
        "po_id", "supplier", "product", "po_date", "ordered_qty",
        "received_qty", "defective_units", "unit_price", "po_unit_price",
        "po_status", "received_date", "promised_date", "exposure",
        "source_row", "source_file",
    ]
    cols = [column for column in preferred_evidence_columns if column in ev.columns]
    if not cols:
        cols = [
            column for column in ev.columns
            if column not in {"finding_id", "analysis_id", "company_id"}
        ]
if ev.empty:
    st.warning(
        "No transaction-level evidence rows are linked to this finding in the current analysis. "
        "The issue summary alone is not enough to verify affected purchase orders."
    )
else:
    reference_column = next(
        (column for column in ("po_id", "order_id", "purchase_order_id") if column in ev.columns),
        None,
    )
    if reference_column:
        reference_values = ev[reference_column].astype("string").str.strip()
        valid_references = reference_values.notna() & reference_values.ne("")
        unique_references = reference_values[valid_references].nunique()
        missing_references = int((~valid_references).sum())
        st.caption(
            f"{unique_references:,} unique purchase-order reference(s) linked; "
            f"{missing_references:,} evidence row(s) have no usable order reference."
        )
        if missing_references:
            st.warning(
                "Some evidence rows cannot be opened or independently traced to a purchase order "
                "because the source reference is missing. No reference has been invented."
            )
    else:
        st.warning(
            "The linked evidence has no recognised purchase-order reference column. "
            "Review the source identifiers below before treating it as transaction-level traceability."
        )
    view = ev.sort_values("exposure", ascending=False) if "exposure" in ev.columns else ev
    st.dataframe(
        view[cols].head(25).rename(columns=plain.EVIDENCE_LABELS),
        hide_index=True,
        width="stretch",
    )
    st.caption(
        f"This grouped issue contains {len(ev):,} supporting evidence row(s). "
        "Showing up to 25 records; the count is not necessarily the number of unique orders."
    )

with st.expander("Explain this finding with Hybrid AI", expanded=False):
    st.caption(
        "Hybrid AI receives only this finding's verified summary from your authenticated "
        "company workspace. Review the summary and choose whether cloud fallback is allowed."
    )
    hybrid_ai.render_finding_explainer(r, ev, cur)


st.markdown("#### What may have caused this")
st.write(
    plain.CAUSE.get(
        r["finding_type"],
        "The available records do not establish the root cause. Check the original "
        "purchase order, supplier documentation and related receiving or invoice records.",
    )
)
st.caption("These are possibilities until someone investigates.")
st.markdown("#### What we recommend")
st.write(
    plain.ACTION.get(
        r["finding_type"],
        "Verify the supporting records, contact the responsible procurement owner, "
        "document the outcome and record any corrective action.",
    )
)

ex = w.get("explanations")
# Older or optional explanation exports may exist without the legacy lookup
# columns. They must never prevent the verified findings and evidence from loading.
required_explanation_columns = {"record_ref", "entity", "explanation"}
if ex is not None and required_explanation_columns.issubset(set(ex.columns)):
    row = ex[(ex["record_ref"] == fid) & (ex["entity"] == r["entity"])]
    if len(row):
        with st.expander("Detailed AI summary (earlier wording, being simplified)"):
            st.write(row.iloc[0]["explanation"])
            st.caption("AI summaries can contain mistakes. Check them against the records above.")

st.markdown("#### Investigation status")
with st.form(f"case_{fid}"):
    status = st.selectbox("Status", ["Open", "Investigating", "Resolved"], index=["Open", "Investigating", "Resolved"].index(case["status"]))
    owner = st.text_input("Assigned to", case["owner"])
    due_value = None
    if case.get("due_date"):
        try:
            due_value = datetime.strptime(case["due_date"], "%Y-%m-%d").date()
        except ValueError:
            due_value = None
    due_date = st.date_input("Target completion date", value=due_value)
    outcome_options = [
        "Not recorded", "Issue confirmed and corrected",
        "Supplier credit or recovery confirmed", "No issue confirmed",
        "Process or control improved", "Other outcome",
    ]
    saved_outcome = case.get("resolution_outcome") or "Not recorded"
    if saved_outcome not in outcome_options:
        outcome_options.append(saved_outcome)
    resolution_outcome = st.selectbox(
        "Resolution outcome", outcome_options,
        index=outcome_options.index(saved_outcome),
        help="Choose the verified outcome. Record any recovered amount separately in the supporting finance records.",
    )
    note = st.text_area("Investigation notes", case["note"])
    if st.form_submit_button("Save"):
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
        if status != case["status"]:
            case["history"].append(f"{stamp}: status changed from {case['status']} to {status}")
        if owner != case["owner"]:
            case["history"].append(f"{stamp}: assigned to {owner or 'nobody'}")
        due_date_text = due_date.isoformat() if due_date else ""
        outcome_text = "" if resolution_outcome == "Not recorded" else resolution_outcome
        if note != case["note"]:
            case["history"].append(f"{stamp}: notes updated")
        if due_date_text != case.get("due_date", ""):
            case["history"].append(f"{stamp}: target completion date set to {due_date_text or 'not set'}")
        if outcome_text != case.get("resolution_outcome", ""):
            case["history"].append(f"{stamp}: resolution outcome updated to {outcome_text or 'not recorded'}")
        case.update(
            status=status, owner=owner, note=note,
            due_date=due_date_text, resolution_outcome=outcome_text,
        )
        workspace.save_case(fid, case)
        st.rerun()
with st.form(f"case_comment_{fid}", clear_on_submit=True):
    comment = st.text_area(
        "Add an investigation update",
        placeholder="Record a supplier response, evidence review, follow-up action or next step.",
        max_chars=4000,
    )
    if st.form_submit_button("Add update"):
        clean_comment = str(comment or "").strip()
        if clean_comment:
            stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
            case["history"].append(f"{stamp}: follow-up comment — {clean_comment}")
            workspace.save_case(fid, case)
            st.rerun()
        else:
            st.warning("Enter an update before saving.")

if case["history"]:
    with st.expander("Investigation activity history", expanded=True):
        for h in reversed(case["history"]):
            st.write("• " + h)
