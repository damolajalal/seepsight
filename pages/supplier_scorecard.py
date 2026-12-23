"""Transparent supplier performance scorecard from validated monthly evidence."""
import pandas as pd
import streamlit as st

from seepsight import supplier_intelligence, ui, workspace


w = workspace.current()
currency = str(w.get("cur", "NGN") or "NGN")
ui.page_header(
    "Supplier Scorecard",
    "Compare supplier delivery, fulfilment and purchasing evidence without hiding missing data.",
)
st.caption(
    "Totals cover the available analysis period. Rates and averages are shown for each "
    "supplier's latest month with data; they are not full-period averages."
)

supplier_month = w.get("supplier_month")
if not isinstance(supplier_month, pd.DataFrame) or supplier_month.empty:
    st.info(
        "Supplier performance records are not available in this workspace. "
        "Connect purchase-order and delivery data, then run an analysis."
    )
    st.stop()

try:
    scorecards = supplier_intelligence.build_supplier_scorecard(supplier_month)
except (TypeError, ValueError) as exc:
    st.error(f"Supplier scorecard could not be prepared: {exc}")
    st.stop()

if not scorecards:
    st.info("No supplier names with valid monthly records were found.")
    st.stop()

total_orders = sum(row.get("total_orders") or 0 for row in scorecards)
total_exposure = sum(row.get("total_potential_exposure") or 0 for row in scorecards)
metric_a, metric_b, metric_c = st.columns(3)
metric_a.metric("Suppliers tracked", len(scorecards))
metric_b.metric("Purchase orders", f"{total_orders:,.0f}")
metric_c.metric("Potential exposure to review", f"{currency} {total_exposure:,.2f}")

def _rate(value):
    return f"{value:.1%}" if value is not None else "Not recorded"


def _number(value):
    return f"{value:,.2f}" if value is not None else "Not recorded"


st.markdown("### Supplier comparison")
table_rows = []
for row in scorecards:
    latest = row["latest_month_metrics"]
    table_rows.append({
        "Supplier": row["supplier"],
        "Orders": row["total_orders"] if row["total_orders"] is not None else "Not recorded",
        "Spend": _number(row["total_spend"]),
        "Late orders": row["total_late_orders"] if row["total_late_orders"] is not None else "Not recorded",
        "Delivery records": row["total_delivery_observed_orders"] if row["total_delivery_observed_orders"] is not None else "Not recorded",
        "Eligible receipt orders": row["total_eligible_receipt_orders"] if row["total_eligible_receipt_orders"] is not None else "Not recorded",
        "Latest month": row["latest_month"],
        "Latest late rate": _rate(latest["late_rate"]),
        "Latest fill rate": _rate(latest["fill_rate"]),
        "Latest shortfall rate": _rate(latest["shortfall_rate"]),
        "Price variance orders": row["total_price_variance_orders"] if row["total_price_variance_orders"] is not None else "Not recorded",
        "Potential exposure to review": _number(row["total_potential_exposure"]),
    })
st.dataframe(pd.DataFrame(table_rows), hide_index=True, use_container_width=True)
st.caption(
    "No single supplier grade is calculated. Missing delivery, receipt or invoice evidence "
    "is shown as not recorded rather than treated as poor performance."
)

st.markdown("### Supplier detail")
supplier_names = [row["supplier"] for row in scorecards]
selected_supplier = st.selectbox("Choose a supplier", supplier_names)
selected_scorecard = next(row for row in scorecards if row["supplier"] == selected_supplier)
monthly = supplier_month[
    supplier_month["supplier"].astype("string").str.strip() == selected_supplier
].copy()
monthly["po_month"] = monthly["po_month"].astype("string")
monthly = monthly.sort_values("po_month")

latest = selected_scorecard["latest_month_metrics"]
coverage = selected_scorecard["metric_coverage"]
detail_a, detail_b, detail_c, detail_d = st.columns(4)
detail_a.metric("Latest month", selected_scorecard["latest_month"])
detail_b.metric("Late delivery rate", _rate(latest["late_rate"]))
detail_c.metric("Goods fill rate", _rate(latest["fill_rate"]))
detail_d.metric("Shortfall rate", _rate(latest["shortfall_rate"]))

coverage_rows = [
    {"Metric": field.replace("_", " ").title(), "Months with data": count,
     "Months observed": selected_scorecard["months_observed"]}
    for field, count in coverage.items()
]
with st.expander("Evidence coverage for latest-month metrics"):
    st.dataframe(pd.DataFrame(coverage_rows), hide_index=True, use_container_width=True)

chart_fields = [
    field for field in ("late_rate", "fill_rate", "shortfall_rate")
    if field in monthly.columns and pd.to_numeric(monthly[field], errors="coerce").notna().any()
]
if chart_fields:
    chart = monthly[["po_month", *chart_fields]].copy()
    for field in chart_fields:
        chart[field] = pd.to_numeric(chart[field], errors="coerce") * 100
    chart = chart.set_index("po_month").rename(columns={
        "late_rate": "Late delivery rate (%)",
        "fill_rate": "Goods fill rate (%)",
        "shortfall_rate": "Shortfall rate (%)",
    })
    st.line_chart(chart, use_container_width=True)
else:
    st.info("No monthly delivery or fulfilment rates are recorded for this supplier.")

detail_columns = [
    field for field in (
        "po_month", "orders", "late_orders", "avg_days_late", "late_rate",
        "fill_rate", "short_units", "shortfall_rate", "price_variance_orders",
        "potential_exposure",
    )
    if field in monthly.columns
]
if detail_columns:
    st.markdown("**Monthly source metrics**")
    st.dataframe(monthly[detail_columns], hide_index=True, use_container_width=True)

st.caption(
    "Potential exposure is an amount to investigate, not a confirmed loss. "
    "Supplier metrics depend on the fields available in the connected source data."
)
