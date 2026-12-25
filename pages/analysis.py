"""Switchable procurement analysis workspace.

The existing Overview remains the executive landing page. This page exposes
deeper analytical sections without replacing or duplicating the dashboard.
"""
import pandas as pd
import streamlit as st

from seepsight import chart_engine, temporal_analytics, ui, workspace
from seepsight.dashboard_metrics import compute_executive_metrics


w = workspace.current(allow_empty=True)
if w is None:
    ui.page_header("Analysis", "Connect procurement records to explore deeper analysis.")
    st.page_link("pages/connect.py", label="Connect procurement data", icon=":material/database_upload:")
    st.stop()

currency = w.get("cur", "NGN")
demo_workspace = bool(w.get("demo_mode"))
ui.page_header(
    "Procurement analysis",
    "Explore trends, issues, commodities, suppliers, market references, financial exposure and relationships.",
)

def frame(name):
    value = w.get(name)
    return value.copy() if isinstance(value, pd.DataFrame) else pd.DataFrame()

# Streamlit assigns element IDs from chart configuration. Several sections can
# render the same Plotly figure, so give each chart instance a stable,
# page-local unique key to prevent DuplicateElementId crashes.
_chart_instance = 0


def show_chart(data, question, empty_message):
    global _chart_instance
    if data.empty:
        st.info(ui.evidence_status_message("unavailable", "Chart source data"))
        st.caption(empty_message)
        return
    choices = chart_engine.available_chart_types(data, question)
    selected_view = "Recommended"
    if len(choices) > 2:
        _chart_instance += 1
        selected_view = st.radio(
            "Visualisation", choices, horizontal=True,
            key=f"analysis_chart_view_{_chart_instance}",
            label_visibility="collapsed",
        )
    if selected_view == "Table":
        st.dataframe(data, hide_index=True, use_container_width=True)
        return True
    requested_type = selected_view.casefold() if selected_view != "Recommended" else None
    figure = chart_engine.build_chart(
        data, question, currency=currency, chart_type=requested_type
    )
    if figure is None:
        st.info("There is not enough comparable information in these records to build this chart yet.")
    else:
        _chart_instance += 1
        st.plotly_chart(
            figure, use_container_width=True,
            key=f"analysis_plotly_chart_{_chart_instance}",
        )
    return False

monthly = frame("monthly")
findings = frame("findings")
evidence = frame("evidence")
supplier_exposure = frame("exposure")
supplier_month = frame("supplier_month")
commodity_month = frame("commodity_month")
supplemental = w.get("supplemental_tables")
supplemental = supplemental if isinstance(supplemental, dict) else {}
market_prices = supplemental.get("market_prices")
market_prices = market_prices.copy() if isinstance(market_prices, pd.DataFrame) else pd.DataFrame()

tabs = st.tabs([
    "Overview", "Trends", "Issues", "Commodities", "Suppliers",
    "Market", "Financial exposure", "Relationships",
])

with tabs[0]:
    executive_metrics = compute_executive_metrics(monthly, findings, evidence)
    spend = executive_metrics["spend_reviewed"]
    orders = executive_metrics["transactions_reviewed"]
    exposure_total = executive_metrics["potential_exposure"]
    a, b, c = st.columns(3)
    a.metric("Purchasing value reviewed", f"{spend:,.2f}" if demo_workspace and spend is not None else f"{currency} {spend:,.2f}" if spend is not None else "Not available")
    b.metric("Purchase orders represented", f"{int(orders):,}" if orders is not None else "Not available")
    c.metric("Potential exposure", f"{exposure_total:,.2f}" if demo_workspace and len(findings) else f"{currency} {exposure_total:,.2f}" if len(findings) else "Not available")
    left, right = st.columns(2)
    with left:
        st.markdown("**Purchasing activity**")
        show_chart(monthly, "purchasing spend trend over time", "Monthly purchasing records are not available.")
    with right:
        st.markdown("**Supplier exposure**")
        show_chart(supplier_exposure, "which suppliers have the highest exposure", "Supplier exposure is not available.")

with tabs[1]:
    st.markdown("### Purchasing and risk trends")
    trend_granularity = st.radio(
        "Time granularity", ["Monthly", "Yearly"],
        horizontal=True, key="analysis_trend_granularity",
    )
    trend_monthly = temporal_analytics.aggregate_time_granularity(monthly, trend_granularity)
    trend_suppliers = temporal_analytics.aggregate_time_granularity(supplier_month, trend_granularity)
    trend_commodities = temporal_analytics.aggregate_time_granularity(commodity_month, trend_granularity)
    show_chart(
        trend_monthly,
        f"{trend_granularity.casefold()} purchasing spend trend over time",
        f"{trend_granularity} purchasing data is not available.",
    )
    show_chart(
        trend_suppliers,
        f"{trend_granularity.casefold()} supplier risk trend over time",
        f"{trend_granularity} supplier records are not available.",
    )
    show_chart(
        trend_commodities,
        f"{trend_granularity.casefold()} commodity buying price trend over time",
        f"{trend_granularity} commodity records are not available.",
    )

with tabs[2]:
    st.markdown("### Issue patterns")
    table_selected = show_chart(findings, "which issue types contribute the most exposure", "No finding records are available.")
    if not findings.empty and not table_selected:
        st.dataframe(findings, hide_index=True, use_container_width=True)

with tabs[3]:
    st.markdown("### Commodity performance")
    table_selected = show_chart(commodity_month, "commodity buying price trend over time", "No comparable commodity records are available.")
    if not commodity_month.empty and not table_selected:
        st.dataframe(commodity_month, hide_index=True, use_container_width=True)

with tabs[4]:
    st.markdown("### Supplier performance and exposure")
    exposure_table_selected = show_chart(supplier_exposure, "which suppliers have the highest potential exposure", "Supplier exposure is not available.")
    show_chart(supplier_month, "supplier performance over time", "Supplier performance history is not available.")
    if not supplier_exposure.empty and not exposure_table_selected:
        st.dataframe(supplier_exposure, hide_index=True, use_container_width=True)

with tabs[5]:
    st.markdown("### Market references")
    st.caption("Comparisons are matched on product, month, currency and unit of measure. Only benchmark records with a recorded source are eligible.")
    required_actual = {"product", "po_month", "avg_po_unit_price", "unit_of_measure", "currency"}
    required_market = {"product", "market_price_date", "market_price", "unit_of_measure", "currency", "market_source"}
    comparison = pd.DataFrame()
    if required_actual.issubset(commodity_month.columns) and required_market.issubset(market_prices.columns):
        actual = commodity_month[list(required_actual)].copy()
        market = market_prices[list(required_market)].copy()
        actual["_product_key"] = actual["product"].astype(str).str.strip().str.casefold()
        market["_product_key"] = market["product"].astype(str).str.strip().str.casefold()
        actual["_unit_key"] = actual["unit_of_measure"].astype(str).str.strip().str.casefold()
        market["_unit_key"] = market["unit_of_measure"].astype(str).str.strip().str.casefold()
        actual["_currency_key"] = actual["currency"].astype(str).str.strip().str.upper()
        market["_currency_key"] = market["currency"].astype(str).str.strip().str.upper()
        actual["_month"] = actual["po_month"].astype(str).str[:7]
        market["_month"] = pd.to_datetime(market["market_price_date"], errors="coerce").dt.to_period("M").astype(str)
        market["market_price"] = pd.to_numeric(market["market_price"], errors="coerce")
        market = market.dropna(subset=["market_price", "_month", "market_source"])
        market = market[market["market_source"].astype(str).str.strip().ne("")]
        market = market.groupby(
            ["_product_key", "_unit_key", "_currency_key", "_month"], as_index=False
        ).agg(
            market_price=("market_price", "mean"),
            market_source=("market_source", lambda values: ", ".join(sorted(set(values.astype(str))))),
        )
        comparison = actual.merge(
            market,
            on=["_product_key", "_unit_key", "_currency_key", "_month"],
            how="inner",
        )
        comparison["avg_po_unit_price"] = pd.to_numeric(comparison["avg_po_unit_price"], errors="coerce")
        comparison = comparison.dropna(subset=["avg_po_unit_price", "market_price"])
        comparison = comparison.rename(columns={"po_month": "month"})
    if comparison.empty:
        if market_prices.empty:
            st.info("No market-price reference table is connected. Seepsight will not invent market prices or present historical buying prices as live market benchmarks.")
        else:
            st.info("No like-for-like comparison is available yet. Check that internal and market records share product, month, currency and unit, and that the benchmark source is recorded.")
            st.dataframe(market_prices, hide_index=True, use_container_width=True)
    else:
        show_chart(comparison, "compare actual prices against market benchmark over time", "The matched records are not sufficient for a comparison chart.")
        st.dataframe(comparison[["product", "month", "avg_po_unit_price", "market_price", "currency", "unit_of_measure", "market_source"]], hide_index=True, use_container_width=True)

with tabs[6]:
    st.markdown("### Financial exposure")
    if supplier_exposure.empty:
        st.info("No supplier-level exposure records are available.")
    else:
        show_chart(supplier_exposure, "exposure components by supplier", "Exposure records are not available.")
        st.dataframe(supplier_exposure, hide_index=True, use_container_width=True)
    st.caption("Potential exposure is an investigation amount, not a confirmed financial loss.")

with tabs[7]:
    st.markdown("### Procurement relationships")
    if evidence.empty:
        st.info("No linked evidence records are available for relationship analysis.")
    else:
        show_chart(evidence, "supplier to commodity to issue flow", "The evidence table does not contain supplier, commodity, issue and exposure fields together.")
        relationship_cols = [c for c in ("supplier", "product", "finding_type", "po_id", "exposure") if c in evidence.columns]
        if relationship_cols:
            st.dataframe(evidence[relationship_cols].head(500), hide_index=True, use_container_width=True)
