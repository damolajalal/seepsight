import pandas as pd
import streamlit as st

from seepsight import plain, ui, workspace

w = workspace.current()
cur = w.get("cur", "NGN")
ui.page_header("Suppliers", "Review supplier exposure, performance records and suppliers that may need attention.")

performance = w.get("supplier_performance")
if isinstance(performance, pd.DataFrame) and not performance.empty:
    st.markdown("### Supplier performance scorecard")
    display_columns = [
        column for column in [
            "supplier", "orders", "delivered_orders", "avg_lead_days",
            "delivery_date_coverage", "on_time_rate", "on_time_data_coverage",
            "fill_rate", "fill_data_coverage", "receipt_quantity_valid_coverage",
            "receipt_quantity_anomaly_count", "defect_rate", "defect_data_coverage", "compliance_rate",
            "compliance_data_coverage", "overall_score", "ranking_status",
        ] if column in performance.columns
    ]
    labels = {
        "supplier": "Supplier", "orders": "Orders", "delivered_orders": "Delivered / partial",
        "avg_lead_days": "Average order-to-delivery days",
        "delivery_date_coverage": "Delivery-date coverage",
        "on_time_rate": "On-time delivery rate", "on_time_data_coverage": "On-time data coverage",
        "fill_rate": "Quantity fulfilment rate", "fill_data_coverage": "Fulfilment data coverage",
        "receipt_quantity_valid_coverage": "Valid receipt-quantity coverage",
        "receipt_quantity_anomaly_count": "Invalid receipt quantities",
        "defect_rate": "Defective quantity rate", "defect_data_coverage": "Defect-data coverage",
        "compliance_rate": "Recorded compliance rate",
        "compliance_data_coverage": "Compliance-data coverage",
        "overall_score": "Comparable overall score / 100",
        "ranking_status": "Ranking availability",
    }
    shown = performance[display_columns].rename(columns=labels)
    percentage_columns = [
        labels[column] for column in (
            "delivery_date_coverage", "on_time_rate", "on_time_data_coverage",
            "fill_rate", "fill_data_coverage", "receipt_quantity_valid_coverage",
            "defect_rate", "defect_data_coverage",
            "compliance_rate", "compliance_data_coverage",
        ) if column in display_columns
    ]
    formatters = {column: "{:.1%}" for column in percentage_columns}
    if "Comparable overall score / 100" in shown.columns:
        formatters["Comparable overall score / 100"] = "{:.1f}"
    if "Average order-to-delivery days" in shown.columns:
        formatters["Average order-to-delivery days"] = "{:.1f}"
    st.dataframe(
        shown.style.format(formatters, na_rep="Not available"),
        hide_index=True,
        use_container_width=True,
    )
    if "overall_score" in performance.columns and performance["overall_score"].notna().any():
        winner = performance.loc[performance["overall_score"].idxmax()]
        st.success(
            f"Best comparable supplier: {winner['supplier']} "
            f"(score {float(winner['overall_score']):.1f}/100). "
            "The score uses on-time delivery, fulfilment, quality and compliance, "
            "and is shown only when all four measures have adequate data coverage."
        )
    else:
        st.info(
            "An overall best-supplier ranking is withheld because one or more core measures "
            "cannot be calculated reliably. In particular, on-time delivery needs promised dates, "
            "and fulfilment needs received quantities. Available quality and compliance indicators "
            "are shown separately rather than being presented as a complete supplier score."
        )
        if {"supplier", "compliance_rate"}.issubset(performance.columns):
            best_compliance = performance.dropna(subset=["compliance_rate"]).sort_values(
                "compliance_rate", ascending=False
            )
            quality = performance.copy()
            if {"defect_rate", "defect_data_coverage"}.issubset(quality.columns):
                quality = quality[
                    quality["defect_rate"].notna()
                    & pd.to_numeric(quality["defect_data_coverage"], errors="coerce").ge(0.80)
                ].sort_values("defect_rate", ascending=True)
            else:
                quality = pd.DataFrame()
            indicators = []
            if not best_compliance.empty:
                top = best_compliance.iloc[0]
                indicators.append(
                    f"highest recorded compliance: {top['supplier']} "
                    f"({float(top['compliance_rate']):.1%})"
                )
            if not quality.empty:
                top = quality.iloc[0]
                indicators.append(
                    f"lowest observed defect rate with at least 80% data coverage: "
                    f"{top['supplier']} ({float(top['defect_rate']):.1%})"
                )
            if indicators:
                st.caption(
                    "Strongest available indicators — " + "; ".join(indicators)
                    + ". These do not establish an overall supplier winner."
                )
elif isinstance(performance, pd.DataFrame):
    st.info("Supplier performance cannot be summarised until supplier-level order records are available.")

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
    st.info("No supplier had a potential extra cost to review in these records.")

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
        display_columns = [
            column for column in ["po_month", "avg_days_late", "fill_rate"]
            if column in monthly.columns
        ]
        labels = {
            "po_month": "Month",
            "avg_days_late": "Average days late",
            "fill_rate": "Share of ordered goods received",
        }
        st.dataframe(
            monthly[display_columns].rename(columns=labels),
            hide_index=True,
            width="stretch",
        )
        st.caption("Trend charts are available on the Findings page; this page keeps the supplier-level records.")
    else:
        st.info("No supplier names are available in the monthly delivery records.")
elif isinstance(sm, pd.DataFrame) and not sm.empty:
    st.info("Monthly delivery records exist, but supplier or month fields are missing.")
else:
    st.info("Monthly delivery performance records are not available for this workspace.")
