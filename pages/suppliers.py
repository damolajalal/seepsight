import pandas as pd
import streamlit as st

from seepsight import plain, ui, workspace
from seepsight.supplier_intelligence import delivery_coverage_labels

w = workspace.current()
cur = w.get("cur", "NGN")
ui.page_header("Suppliers", "Review supplier exposure, performance records and suppliers that may need attention.")

if w.get("demo_mode"):
    supplier_table = (w.get("supplemental_tables") or {}).get("suppliers")
    if isinstance(supplier_table, pd.DataFrame) and not supplier_table.empty:
        st.markdown("### Demo supplier register")
        st.dataframe(supplier_table, hide_index=True, use_container_width=True)
        st.caption(
            "Synthetic supplier master records for demonstration only. Status and performance "
            "must be checked against current supplier documentation in real deployments."
        )

ex = w.get("exposure")
if isinstance(ex, pd.DataFrame) and not ex.empty:
    if {"supplier", "total"}.issubset(ex.columns):
        st.markdown("### Potential extra cost to review, by supplier")
        show = ex.rename(columns={**plain.CHECK_LABELS, "supplier": "Supplier", "total": "Total to review"})
        st.dataframe(
            show.style.format({c: "{:,.0f}" for c in show.columns if c != "Supplier"}),
            hide_index=True,
            width="stretch",
        )
        st.caption(f"Amounts are in {cur}. They are amounts to review, not confirmed losses.")
    else:
        st.info("Supplier exposure records exist, but the expected supplier and amount fields are unavailable.")
else:
    st.info(
        "Supplier-level potential exposure is not available for this workspace. "
        "This may mean no exposure was identified, or that the available findings "
        "do not contain enough supplier-linked financial evidence to calculate it."
    )

findings = w.get("findings")
if isinstance(findings, pd.DataFrame) and not findings.empty and "finding_type" in findings.columns:
    watch = findings[findings["finding_type"] == "Supplier performance decline"]
    if not watch.empty:
        st.markdown("### Suppliers to watch")
        for _, row in watch.iterrows():
            st.warning(plain.what_we_found(row, None, cur))

sm = w.get("supplier_month")
st.markdown("### Monthly delivery performance records")
required_columns = {"supplier", "po_month"}
if isinstance(sm, pd.DataFrame) and not sm.empty and required_columns.issubset(sm.columns):
    suppliers = sorted(sm["supplier"].dropna().astype(str).unique())
    if suppliers:
        sup = st.selectbox("Choose a supplier", suppliers)
        monthly = sm[sm["supplier"].astype(str) == sup].sort_values("po_month").copy()
        coverage = monthly.apply(
            lambda row: delivery_coverage_labels(
                row.get("orders"),
                row.get("delivery_observed_orders"),
                row.get("late_orders"),
            ),
            axis=1,
        )
        monthly["delivery_evidence_coverage"] = coverage.map(lambda item: item["coverage"])
        monthly["delivery_evidence_assessment"] = coverage.map(lambda item: item["assessment"])
        display_columns = [
            column for column in [
                "po_month", "orders", "delivery_observed_orders",
                "delivery_evidence_coverage", "delivery_evidence_assessment",
                "late_orders", "late_rate", "avg_days_late", "fill_rate",
                "receipt_observed_orders", "source_po_ids",
                "delivery_evidence_po_ids", "fill_rate_evidence_po_ids",
                "receipt_evidence_po_ids",
            ]
            if column in monthly.columns
        ]
        labels = {
            "po_month": "Month",
            "orders": "Purchase orders",
            "delivery_observed_orders": "Orders with delivery-date evidence",
            "delivery_evidence_coverage": "Delivery evidence coverage",
            "delivery_evidence_assessment": "Delivery assessment",
            "late_orders": "Recorded late orders",
            "late_rate": "Late rate (observed orders)",
            "avg_days_late": "Average days late (observed orders)",
            "fill_rate": "Share of ordered goods received",
            "source_po_ids": "Source PO IDs",
            "delivery_evidence_po_ids": "PO IDs supporting delivery-date metrics",
            "fill_rate_evidence_po_ids": "PO IDs supporting received-quantity fill rate",
            "receipt_observed_orders": "Orders with receipt records",
            "receipt_evidence_po_ids": "PO IDs with recorded receipt date or quantity",
        }
        st.dataframe(
            monthly[display_columns].rename(columns=labels),
            hide_index=True,
            width="stretch",
        )
        st.caption(
            "These are recorded monthly supplier metrics, not a complete delivery history. "
            "Delivery-date metrics are supported by the listed PO IDs with both promised and received dates; "
            "receipt IDs indicate recorded receipt fields. Missing months or fields are not interpreted as zero performance."
        )
    else:
        st.info("No supplier names are available in the monthly delivery records.")
elif isinstance(sm, pd.DataFrame) and not sm.empty:
    st.info("Monthly delivery records exist, but supplier or month fields are missing.")
else:
    st.info(f"{ui.evidence_status_message('unavailable', 'Monthly delivery performance records')}")
