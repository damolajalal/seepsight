"""Switchable procurement analysis workspace.

The existing Overview remains the executive landing page. This page exposes
deeper analytical sections without replacing or duplicating the dashboard.
"""
import pandas as pd
import streamlit as st

from seepsight import chart_engine, ui, workspace


w = workspace.current(allow_empty=True)
if w is None:
    ui.page_header("Analysis", "Connect procurement records to explore deeper analysis.")
    st.page_link("pages/connect.py", label="Connect procurement data", icon=":material/database_upload:")
    st.stop()

currency = w.get("cur", "NGN")
ui.page_header(
    "Procurement analysis",
    "Explore trends, issues, commodities, suppliers, market references, financial exposure and relationships.",
)

def frame(name):
    value = w.get(name)
    return value.copy() if isinstance(value, pd.DataFrame) else pd.DataFrame()

def show_chart(data, question, empty_message):
    if data.empty:
        st.info(empty_message)
        return
    figure = chart_engine.build_chart(data, question, currency=currency)
    if figure is None:
        st.info("There is not enough comparable information in these records to build this chart yet.")
    else:
        st.plotly_chart(figure, use_container_width=True)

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
    spend = pd.to_numeric(monthly.get("spend", pd.Series(dtype=float)), errors="coerce").sum()
    orders = pd.to_numeric(monthly.get("orders", pd.Series(dtype=float)), errors="coerce").sum()
    exposure_total = pd.to_numeric(supplier_exposure.get("total", pd.Series(dtype=float)), errors="coerce").sum()
    a, b, c = st.columns(3)
    a.metric("Purchasing value reviewed", f"{currency} {spend:,.2f}" if len(monthly) else "Not available")
    b.metric("Purchase orders represented", f"{int(orders):,}" if len(monthly) else "Not available")
    c.metric("Potential exposure", f"{currency} {exposure_total:,.2f}" if len(supplier_exposure) else "Not available")
    left, right = st.columns(2)
    with left:
        st.markdown("**Purchasing activity**")
        show_chart(monthly, "purchasing spend trend over time", "Monthly purchasing records are not available.")
    with right:
        st.markdown("**Supplier exposure**")
        show_chart(supplier_exposure, "which suppliers have the highest exposure", "Supplier exposure is not available.")

with tabs[1]:
    st.markdown("### Purchasing and risk trends")
    show_chart(monthly, "purchasing spend trend over time", "Monthly purchasing data is not available.")
    show_chart(supplier_month, "supplier risk trend over time", "Supplier-month records are not available.")
    show_chart(commodity_month, "commodity buying price trend over time", "Commodity-month records are not available.")

with tabs[2]:
    st.markdown("### Issue patterns")
    show_chart(findings, "which issue types contribute the most exposure", "No finding records are available.")
    if not findings.empty:
        st.dataframe(findings, hide_index=True, use_container_width=True)

with tabs[3]:
    st.markdown("### Commodity performance")
    show_chart(commodity_month, "commodity buying price trend over time", "No comparable commodity records are available.")
    if not commodity_month.empty:
        st.dataframe(commodity_month, hide_index=True, use_container_width=True)

with tabs[4]:
    st.markdown("### Supplier performance and exposure")
    show_chart(supplier_exposure, "which suppliers have the highest potential exposure", "Supplier exposure is not available.")
    show_chart(supplier_month, "supplier performance over time", "Supplier performance history is not available.")
    if not supplier_exposure.empty:
        st.dataframe(supplier_exposure, hide_index=True, use_container_width=True)

with tabs[5]:
    st.markdown("### Market references")
    st.caption("Market comparisons require uploaded or connected benchmark records with a source, date, currency and comparable unit.")
    if market_prices.empty:
        st.info("No market-price reference table is connected. Seepsight will not invent market prices or present historical buying prices as live market benchmarks.")
    else:
        show_chart(market_prices, "compare actual prices against market benchmark over time", "The available market records do not contain enough comparable fields.")
        st.dataframe(market_prices, hide_index=True, use_container_width=True)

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
