"""Review invoice, receipt and payment control findings from the current analysis."""
import pandas as pd
import streamlit as st

from seepsight import ui, workspace


CONTROL_TYPES = (
    "Invoice quantity exceeds accepted receipt",
    "Invoice price above PO price",
    "Invoice price exceeds PO price",
    "Duplicate invoice",
    "Duplicate payment reference",
    "Payment without matching invoice",
    "Payments exceed invoice amount",
)


w = workspace.current()
currency = str(w.get("cur", "NGN") or "NGN")
ui.page_header(
    "Check Before You Pay",
    "Review invoice, delivery and payment discrepancies before approving or releasing funds.",
)
st.caption(
    "This page surfaces controls already calculated by the procurement analysis. "
    "It does not approve invoices, initiate payments or treat a review flag as proof of fraud or loss."
)

findings = w.get("findings")
evidence = w.get("evidence")
if not isinstance(findings, pd.DataFrame) or findings.empty:
    st.info(
        "There are no findings in this analysis yet. Run an analysis with purchase-order, "
        "receipt, invoice or payment records to populate the payment controls."
    )
    st.stop()

if "finding_type" not in findings.columns:
    st.warning("The saved findings table does not contain finding types, so payment controls cannot be isolated.")
    st.stop()

available = [name for name in CONTROL_TYPES if findings["finding_type"].astype("string").eq(name).any()]
if not available:
    st.info(
        "No invoice, receipt or payment control findings were produced in this analysis. "
        "This does not necessarily mean the transactions are clear: check that the relevant "
        "receipt, invoice and payment datasets were uploaded and mapped."
    )
    st.markdown("### Source coverage")
    supplemental = w.get("supplemental_tables", {})
    if isinstance(supplemental, dict):
        st.write("Supplemental source tables:", ", ".join(sorted(supplemental)) or "None recorded")
    st.stop()

controls = findings[findings["finding_type"].isin(available)].copy()
metric_cols = st.columns(3)
metric_cols[0].metric("Controls requiring review", len(controls))
metric_cols[1].metric(
    "Affected purchase orders",
    int(controls["po_id"].dropna().astype("string").nunique())
    if "po_id" in controls.columns else "Not recorded",
)
metric_cols[2].metric("Control categories", len(available))

st.markdown("### Review queue")
selected = st.multiselect(
    "Filter control types",
    options=available,
    default=available,
)
visible = controls[controls["finding_type"].isin(selected)].copy()
display_columns = [
    column for column in (
        "finding_type", "entity", "po_id", "first_seen",
        "identified_exposure", "currency", "category", "status", "owner",
    ) if column in visible.columns
]
st.dataframe(visible[display_columns], hide_index=True, use_container_width=True)

st.markdown("### Evidence and recommended checks")
for row in visible.itertuples(index=False):
    values = row._asdict()
    kind = str(values.get("finding_type") or "Payment control")
    entity = str(values.get("entity") or "Unassigned entity")
    with st.expander(f"{kind} — {entity}"):
        po_id = values.get("po_id")
        if po_id is not None and pd.notna(po_id):
            st.write(f"**Purchase order:** {po_id}")
        detail = values.get("description") or values.get("evidence")
        if detail and pd.notna(detail):
            st.write(str(detail))
        if "identified_exposure" in values and pd.notna(values["identified_exposure"]):
            st.metric(
                "Potential exposure to review",
                f"{values.get('currency') or currency} {float(values['identified_exposure']):,.2f}",
            )
        if isinstance(evidence, pd.DataFrame) and not evidence.empty and "finding_id" in evidence.columns:
            finding_id = values.get("finding_id")
            if finding_id is not None and pd.notna(finding_id):
                supporting = evidence[evidence["finding_id"].astype("string") == str(finding_id)]
                if not supporting.empty:
                    st.markdown("**Linked source evidence**")
                    st.dataframe(supporting, hide_index=True, use_container_width=True)
        st.caption(
            "Verify the original purchase order, goods-received note, invoice, credit notes "
            "and bank/payment confirmation before taking action."
        )

st.caption(
    "A discrepancy is a review candidate, not a confirmed loss. Potential exposure is not "
    "the same as recoverable cash. Controls are skipped when required source fields or "
    "comparable supplier, currency or unit context are missing."
)
