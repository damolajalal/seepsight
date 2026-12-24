"""Monthly commodity price movements derived from company price evidence."""
import pandas as pd
import streamlit as st

from seepsight import firestore_db, price_intelligence, ui


account = st.session_state.get("seepsight_auth", {})
account = account if isinstance(account, dict) else {}
company_id = account.get("company_id")
company_name = str(account.get("company_name") or "").strip()
if not company_id or not company_name:
    st.error("Your company identity could not be confirmed. Please sign in again.")
    st.stop()

active_workspace = st.session_state.get("mine")
if isinstance(active_workspace, dict) and active_workspace.get("demo_mode"):
    st.warning(
        "Price Trends uses company price records and is unavailable in the "
        "read-only demo workspace. Switch to your company workspace to continue."
    )
    st.stop()

ui.page_header(
    "Price Trends",
    "See how recorded commodity prices move over time and identify sustained increases or decreases.",
)
st.caption(
    "Trends are calculated only from your company's saved price records. "
    "Each item, exact unit, currency and source type is analysed separately; these are not external market prices."
)

try:
    history_result = firestore_db.get_company_price_history(
        company_id, limit=2000, include_metadata=True
    )
    history = history_result["records"]
    trends = price_intelligence.build_price_trends(history)
except Exception:
    st.error("Company price history could not be loaded. Please retry.")
    st.stop()

if history_result["truncated"]:
    st.warning(
        "This view uses the latest 2,000 matching price records. Older records exist "
        "but are not included, so the displayed trend may not cover your full history."
    )

if not trends:
    st.info(
        "There are no usable historical price records yet. Add records in Best Price Check "
        "to start building monthly commodity trends."
    )
    st.stop()

rising = sum(row["status"] == "rising" for row in trends)
falling = sum(row["status"] == "falling" for row in trends)
limited = sum(row["status"] == "limited_history" for row in trends)
metric_a, metric_b, metric_c = st.columns(3)
metric_a.metric("Items tracked", len(trends))
metric_b.metric("Rising price alerts", rising)
metric_c.metric("Limited history", limited)

st.markdown("### Commodity price movements")
options = {
    f'{row["item"]} · {row["unit"]} · {row["currency"]} · {row["source_type"].replace("_", " ").title()}': row
    for row in trends
}
selected_label = st.selectbox("Select an item and comparison context", list(options))
selected = options[selected_label]

if selected["status"] == "rising":
    st.error(f'Rising prices · {selected["change_percent"]}% change across the recorded period')
elif selected["status"] == "falling":
    st.success(f'Falling prices · {selected["change_percent"]}% change across the recorded period')
elif selected["status"] == "stable":
    st.info(f'Stable prices · {selected["change_percent"]}% change across the recorded period')
else:
    st.warning("Limited history · more monthly records are needed before a trend alert can be issued.")

st.write(selected["reason"])
granularity = st.radio(
    "Trend time view", ["Monthly", "Yearly"],
    horizontal=True, key="price_trends_time_granularity",
)
if granularity == "Monthly":
    summary = pd.DataFrame([
        {
            "Period": month["month"],
            "Median unit price": float(month["median_price"]),
            "Observations": int(month["observation_count"]),
        }
        for month in selected["months"]
    ])
else:
    raw_observations = pd.DataFrame([
        {
            "Observed on": record["observed_on"],
            "Price": record["price"],
        }
        for month in selected["months"]
        for record in month["evidence"]
    ])
    if not raw_observations.empty:
        raw_observations["Observed on"] = pd.to_datetime(
            raw_observations["Observed on"], errors="coerce"
        )
        raw_observations["Price"] = pd.to_numeric(
            raw_observations["Price"], errors="coerce"
        )
        raw_observations = raw_observations.dropna(
            subset=["Observed on", "Price"]
        )
        raw_observations["Period"] = raw_observations["Observed on"].dt.year.astype(str)
        summary = (
            raw_observations.groupby("Period")["Price"]
            .agg(["median", "count"])
            .reset_index()
            .rename(columns={
                "median": "Median unit price",
                "count": "Observations",
            })
            .sort_values("Period")
        )
    else:
        summary = pd.DataFrame(columns=["Period", "Median unit price", "Observations"])

if summary.empty:
    st.info(f"No {granularity.casefold()} price observations are available for this selection.")
else:
    chart_data = summary.set_index("Period")[["Median unit price"]]
    st.line_chart(chart_data, use_container_width=True)
    st.caption(
        f"The chart shows the median of recorded unit prices for each {granularity.casefold()} period. "
        "It does not forecast future prices. The rising/falling status above is assessed from the "
        "underlying monthly history."
    )

st.markdown(f"**{granularity} evidence summary**")
st.dataframe(summary, hide_index=True, use_container_width=True)

with st.expander("View source records used in this trend"):
    evidence_rows = [
        {
            "Date": record["observed_on"],
            "Price": record["price"],
            "Supplier": record.get("supplier") or "Not recorded",
            "Source type": record.get("source_type") or "Unspecified",
            "Record reference": record.get("price_record_id") or "Not available",
        }
        for month in selected["months"]
        for record in month["evidence"]
    ]
    st.dataframe(pd.DataFrame(evidence_rows), hide_index=True, use_container_width=True)

st.markdown("### All tracked items")
overview = pd.DataFrame([
    {
        "Item": row["item"],
        "Unit": row["unit"],
        "Currency": row["currency"],
        "Source type": row["source_type"].replace("_", " ").title(),
        "Trend": row["status"].replace("_", " ").title(),
        "Change": f'{row["change_percent"]}%' if row["change_percent"] is not None else "Not enough history",
        "Months": row["month_count"],
        "Records": row["observation_count"],
    }
    for row in trends
])
st.dataframe(overview, hide_index=True, use_container_width=True)
