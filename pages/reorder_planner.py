"""Evidence-based stock replenishment recommendations."""
import pandas as pd
import streamlit as st

from seepsight import reorder_planner, ui, workspace


w = workspace.current()
ui.page_header(
    "Reorder Planner",
    "Know when stock needs replenishment and estimate quantities from recorded usage and lead time.",
)
st.caption(
    "Recommendations use only recorded stock, daily usage, supplier lead time and safety stock. "
    "No usage period, unit conversion or supplier lead time is guessed."
)

supplemental = w.get("supplemental_tables", {})
inventory = w.get("inventory")
source_name = "workspace inventory"
if not isinstance(inventory, pd.DataFrame) or inventory.empty:
    inventory = None
    if isinstance(supplemental, dict):
        for name, frame in supplemental.items():
            key = str(name).strip().casefold().replace("-", "_").replace(" ", "_")
            if key in {"inventory", "stock", "stock_levels", "inventory_levels"} and isinstance(frame, pd.DataFrame):
                inventory = frame.copy()
                source_name = str(name)
                break

if not isinstance(inventory, pd.DataFrame) or inventory.empty:
    st.info(
        "No inventory table is available in this workspace. Upload or connect an inventory "
        "dataset containing stock_on_hand and, where possible, average_daily_usage, "
        "lead_time_days and safety_stock."
    )
    st.markdown("**Recommended source fields**")
    st.dataframe(pd.DataFrame([
        {"Field": "product_id or sku", "Purpose": "Identify the item"},
        {"Field": "stock_on_hand", "Purpose": "Current available stock quantity"},
        {"Field": "average_daily_usage", "Purpose": "Typical daily consumption"},
        {"Field": "lead_time_days", "Purpose": "Supplier delivery lead time in days"},
        {"Field": "safety_stock", "Purpose": "Additional buffer stock"},
        {"Field": "unit_of_measure", "Purpose": "Make the order quantity unit explicit"},
        {"Field": "as_of_date", "Purpose": "Date the stock snapshot was recorded"},
    ]), hide_index=True, use_container_width=True)
    st.stop()

st.caption(f"Inventory source: {source_name} · {len(inventory):,} source rows")
coverage_days = st.slider(
    "Target stock coverage after replenishment (days)",
    min_value=1, max_value=180, value=30,
    help="The planner estimates enough stock for this many days of recorded average usage, plus safety stock.",
)
try:
    plans = reorder_planner.build_reorder_plan(inventory, target_coverage_days=coverage_days)
except (TypeError, ValueError) as exc:
    st.error(f"Reorder plan could not be calculated: {exc}")
    st.stop()

if not plans:
    st.info("The inventory source contains no rows to assess.")
    st.stop()

reorder_count = sum(row["status"] == "reorder" for row in plans)
healthy_count = sum(row["status"] == "healthy" for row in plans)
incomplete_count = sum(row["status"] == "insufficient_data" for row in plans)
a, b, c = st.columns(3)
a.metric("Items to reorder", reorder_count)
b.metric("Above reorder point", healthy_count)
c.metric("Insufficient data", incomplete_count)

st.markdown("### Replenishment review")
table_rows = []
for row in plans:
    table_rows.append({
        "Product": row["product"],
        "Warehouse": row["warehouse"] or "Not recorded",
        "Stock on hand": row["stock_on_hand"] if row["stock_on_hand"] is not None else "Not recorded",
        "Daily usage": row["average_daily_usage"] if row["average_daily_usage"] is not None else "Not recorded",
        "Lead time (days)": row["lead_time_days"] if row["lead_time_days"] is not None else "Not recorded",
        "Reorder point": row["reorder_point"] if row["reorder_point"] is not None else "Not calculated",
        f"Suggested quantity ({row['unit'] or 'unit not recorded'})": (
            round(row["recommended_order_qty"], 2)
            if row["recommended_order_qty"] is not None else "Not calculated"
        ),
        "Status": row["status"].replace("_", " ").title(),
    })
st.dataframe(pd.DataFrame(table_rows), hide_index=True, use_container_width=True)

st.markdown("### Item-level explanation")
for row in plans:
    with st.expander(f"{row['product']} · {row['status'].replace('_', ' ').title()}"):
        st.write(row["reason"])
        st.write(f"**Stock on hand:** {row['stock_on_hand'] if row['stock_on_hand'] is not None else 'Not recorded'} {row['unit']}")
        st.write(f"**Reorder point:** {row['reorder_point'] if row['reorder_point'] is not None else 'Not calculated'} {row['unit']}")
        st.write(
            f"**Suggested order quantity:** {row['recommended_order_qty']:.2f} {row['unit']}"
            if row["recommended_order_qty"] is not None
            else "**Suggested order quantity:** Not calculated because required inputs are missing."
        )
        if row["as_of_date"] is not None and pd.notna(row["as_of_date"]):
            st.caption(f"Stock snapshot: {row['as_of_date']}")
        st.caption(
            f"Usage source: {row['usage_source'] or 'Not recorded'} · "
            f"Lead-time source: {row['lead_time_source'] or 'Not recorded'} · "
            f"Safety-stock source: {row['safety_stock_source'] or 'Not recorded'}"
        )

st.caption(
    "These are planning estimates, not purchase orders. Confirm stock reservations, open orders, "
    "supplier capacity, pack sizes and current demand before placing a replenishment order."
)
