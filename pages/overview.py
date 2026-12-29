"""Seepsight company procurement overview."""

import pandas as pd
import streamlit as st

from seepsight import plain, temporal_analytics, ui, workspace


# =========================================================
# 1. COMPANY WORKSPACE
# =========================================================

w = workspace.current(allow_empty=True)

if w is None:
    account = st.session_state.get("seepsight_auth", {})
    company_name = (
        account.get("company_name")
        or account.get("company")
        or "your company"
    ).strip()
    display_company = company_name.title()

    ui.page_header(
        f"Welcome to {display_company}",
        "Your procurement intelligence workspace is ready. "
        "Connect your company's data to get started.",
    )

    with st.container(border=True):
        st.caption("YOUR NEXT STEP")
        st.subheader("Bring your procurement data into focus.")
        st.write(
            "Connect your purchasing records to let Seepsight analyse "
            "procurement activity, uncover potential financial leakage, "
            "identify supplier risks and highlight opportunities for improvement."
        )
        st.page_link(
            "pages/connect.py",
            label="Connect your procurement data",
            icon=":material/database_upload:",
            use_container_width=True,
        )

    st.markdown("### How Seepsight works")
    col1, col2, col3 = st.columns(3)
    with col1:
        st.markdown("**01 · Connect**")
        st.write("Upload procurement files or connect your company's database.")
    with col2:
        st.markdown("**02 · Analyse**")
        st.write("Let Seepsight examine purchasing records and identify potential risks.")
    with col3:
        st.markdown("**03 · Take action**")
        st.write("Review supporting evidence, investigate findings and track corrective actions.")

    st.info(
        "Your procurement dashboard will populate with your company's actual "
        "analysis results after data is connected."
    )
    st.stop()


# =========================================================
# 2. NORMALISE AVAILABLE WORKSPACE TABLES
# =========================================================

cur = w.get("cur", "NGN")
demo_workspace = bool(w.get("demo_mode"))


def display_amount(value):
    """Keep demo-video KPI values currency-neutral without changing stored values."""
    if demo_workspace:
        try:
            return f"{float(value):,.0f}"
        except (TypeError, ValueError):
            return "0"
    return ui.money(cur, value)
f = w.get("findings")
mo = w.get("monthly")
evidence = w.get("evidence")
risk = w.get("risk")
supplier_exposure = w.get("exposure")

for name, frame in (
    ("findings", f),
    ("monthly", mo),
    ("evidence", evidence),
    ("risk", risk),
    ("exposure", supplier_exposure),
):
    if frame is None:
        if name == "findings":
            f = pd.DataFrame()
        elif name == "monthly":
            mo = pd.DataFrame()
        elif name == "evidence":
            evidence = pd.DataFrame()
        elif name == "risk":
            risk = pd.DataFrame()
        else:
            supplier_exposure = pd.DataFrame()

company_name = w.get("name", "Your company")

if w.get("demo_mode"):
    supplemental = w.get("supplemental_tables") or {}
    st.info(
        "SEEPSIGHT DEMO WORKSPACE · Illustrative procurement data. "
        "Explore the dashboard, sample supplier register, investigation cases, "
        "14 additional control checks, reports and Gemini."
    )
    with st.expander("Demo dataset coverage", expanded=False):
        coverage = pd.DataFrame([
            {"Source table": name.replace("_", " ").title(), "Sample records": len(frame)}
            for name, frame in supplemental.items()
            if isinstance(frame, pd.DataFrame)
        ])
        if not coverage.empty:
            st.dataframe(coverage, hide_index=True, use_container_width=True)
        st.caption(
            "All supplemental records, including commodity reference values, are synthetic. "
            "They are not live market quotations or real company transactions."
        )


# =========================================================
# 3. EXECUTIVE HEADER
# =========================================================

st.markdown(
    """
    <div class="sp-dashboard-hero">
      <div class="sp-dashboard-eyebrow">PROCUREMENT INTELLIGENCE</div>
      <div class="sp-dashboard-title">Your procurement at a glance</div>
      <div class="sp-dashboard-copy">
        A clear view of purchasing activity, financial exposure and supplier performance.
      </div>
    </div>
    <style>
      .sp-dashboard-hero {
        background: linear-gradient(118deg, #142B3B 0%, #203E50 72%, #47796B 140%);
        border-radius: 16px;
        padding: 25px 28px;
        margin: 0 0 22px 0;
        color: #FFFFFF;
        box-shadow: 0 8px 24px rgba(20,43,59,.10);
      }
      .sp-dashboard-eyebrow {
        color: #B9D9CE;
        font-size: 10px;
        font-weight: 750;
        letter-spacing: 1.7px;
        margin-bottom: 9px;
      }
      .sp-dashboard-title {
        color: #FFFFFF;
        font-size: clamp(22px, 3vw, 30px);
        font-weight: 760;
        letter-spacing: -.8px;
        line-height: 1.2;
        margin-bottom: 8px;
      }
      .sp-dashboard-copy {
        color: #D7E3E5;
        font-size: 14px;
        line-height: 1.6;
      }
      .sp-section-kicker {
        color: #47796B;
        font-size: 10px;
        font-weight: 750;
        letter-spacing: 1.4px;
        text-transform: uppercase;
        margin: 4px 0 5px 0;
      }
      @media (max-width: 768px) {
        .sp-dashboard-hero { padding: 20px 18px; border-radius: 12px; }
      }
    </style>
    """,
    unsafe_allow_html=True,
)

st.caption(f"ACTIVE WORKSPACE  ·  {company_name}")

# Non-PO procurement datasets use the universal analysis view. Do not display
# empty PO-ledger KPIs as if the dataset had been checked for order-level risks.
universal_analysis = (w.get("log") or {}).get("universal_analysis")
if isinstance(universal_analysis, dict):
    st.markdown("### Procurement data intelligence")
    st.info(
        "This workspace was analysed from the procurement records supplied. "
        "No purchase-order ledger was provided, so purchase-order-specific checks "
        "and financial exposure calculations were not run."
    )
    total_records = int(universal_analysis.get("record_count", 0) or 0)
    dataset_count = int(universal_analysis.get("dataset_count", 0) or 0)
    k1, k2, k3 = st.columns(3)
    k1.metric("Records analysed", f"{total_records:,}")
    k2.metric("Dataset types", f"{dataset_count:,}")
    k3.metric("Evidence-based insights", f"{len(universal_analysis.get('insights', [])):,}")

    insights = universal_analysis.get("insights", [])
    if insights:
        st.markdown("#### Signals to review")
        insight_frame = pd.DataFrame(insights)
        preferred = [
            col for col in (
                "type", "dataset", "entity", "severity", "field", "currency",
                "supplier_count", "top_supplier", "top_supplier_share",
                "top_three_share", "hhi", "row_index", "observed_value",
                "peer_median", "peer_observations", "amount_for_review",
                "amount_basis", "basis", "evidence",
            ) if col in insight_frame.columns
        ]
        st.dataframe(insight_frame[preferred], hide_index=True, use_container_width=True)
    else:
        st.caption(
            "No statistical price outliers or supplier concentration signals were produced "
            "from the available mapped fields. This is not a pass on checks that lacked evidence."
        )

    st.markdown("#### Dataset coverage")
    dataset_profiles = universal_analysis.get("datasets", {})
    for dataset_name, profile in dataset_profiles.items():
        with st.expander(f"{dataset_name.replace('_', ' ').title()} · {profile.get('rows', 0):,} records"):
            location_dimensions = profile.get("location_dimensions", {})
            if location_dimensions:
                st.markdown("**Geographic coverage and procurement activity**")
                location_rows = []
                for dimension in ("country", "state", "region", "city"):
                    location = location_dimensions.get(dimension)
                    if location:
                        location_rows.append({
                            "Geography": dimension.title(),
                            "Source column": location.get("source_column"),
                            "Distinct locations": location.get("distinct_values"),
                            "Records covered": location.get("observations"),
                            "Coverage": f"{location.get('coverage', 0) * 100:.1f}%",
                            "Missing": location.get("missing_values"),
                        })
                st.dataframe(pd.DataFrame(location_rows), hide_index=True, use_container_width=True)
                for dimension in ("country", "state", "region", "city"):
                    location = location_dimensions.get(dimension)
                    if location and location.get("top_values"):
                        st.markdown(f"**Records by {dimension}**")
                        st.dataframe(
                            pd.DataFrame(location["top_values"]).rename(
                                columns={"value": dimension.title(), "records": "Records"}
                            ),
                            hide_index=True, use_container_width=True,
                        )
            else:
                st.caption("No explicit country, state/province, region or city columns were recognised in this dataset.")
            source_numeric = profile.get("source_numeric", {})
            if source_numeric:
                st.markdown("**All source indicators (including unmapped columns)**")
                st.caption(
                    f"{len(source_numeric):,} numeric indicators profiled across "
                    f"{profile.get('source_column_count', len(profile.get('columns', []))):,} source columns; "
                    f"{profile.get('recognised_source_columns', 0):,} source columns recognised, including geography. "
                    "These are descriptive statistics; unknown measures are not treated as spend."
                )
                source_rows = [
                    {"Source indicator": field, **values}
                    for field, values in source_numeric.items()
                ]
                st.dataframe(pd.DataFrame(source_rows), hide_index=True, use_container_width=True)
            source_checks = profile.get("source_checks", [])
            if source_checks:
                st.markdown("**Source indicator validation checks**")
                st.dataframe(pd.DataFrame(source_checks), hide_index=True, use_container_width=True)
            source_outliers = profile.get("source_outliers", [])
            if source_outliers:
                st.markdown("**Statistical indicator outliers (review prompts)**")
                st.dataframe(pd.DataFrame(source_outliers), hide_index=True, use_container_width=True)
            numeric_profile = profile.get("numeric", {})
            if numeric_profile:
                numeric_rows = [
                    {"Measure": field.replace("_", " ").title(), **values}
                    for field, values in numeric_profile.items()
                ]
                st.dataframe(pd.DataFrame(numeric_rows), hide_index=True, use_container_width=True)
            totals = profile.get("currency_totals", {})
            if totals:
                is_price = any(values.get("statistic") == "mean" for values in totals.values())
                st.markdown(
                    "**Average recorded unit price (kept separate by currency)**"
                    if is_price else "**Recorded value totals (kept separate by currency)**"
                )
                total_rows = [
                    {"Currency": currency, "Value field": values.get("field"),
                     "Observations": values.get("observations"),
                     "Average" if values.get("statistic") == "mean" else "Total": values.get("value")}
                    for currency, values in totals.items()
                ]
                st.dataframe(pd.DataFrame(total_rows), hide_index=True, use_container_width=True)
            trends = profile.get("time_trends", {})
            for date_field, trend in trends.items():
                periods = pd.DataFrame(trend.get("periods", []))
                if not periods.empty:
                    st.markdown(f"**Trend by {date_field.replace('_', ' ')}**")
                    statistic = trend.get("statistic", "sum")
                    if statistic in periods.columns:
                        st.line_chart(periods.set_index("period")[[statistic]], height=220)
                    elif "records" in periods.columns:
                        st.line_chart(periods.set_index("period")[["records"]], height=220)
            if profile.get("price_outliers"):
                st.markdown("**Price observations requiring review**")
                st.dataframe(pd.DataFrame(profile["price_outliers"]), hide_index=True, use_container_width=True)
            quality = profile.get("quality", {})
            st.caption(
                f"Duplicate rows: {quality.get('duplicate_rows', 0):,} · "
                f"Duplicate key rows: {quality.get('duplicate_key_rows', 0):,} · "
                f"Readiness: {quality.get('readiness', 'not assessed')}"
            )
            missing = quality.get("missing_required_fields", [])
            if missing:
                st.warning("Expected fields not present: " + ", ".join(missing))

    st.markdown("#### Available checks")
    for detector, status in (w.get("log") or {}).get("detectors", {}).items():
        if status == "ready":
            st.write(f"✓ {detector} — required fields mapped")
        else:
            st.write(f"• {detector} — not run: {status}")
    st.caption(
        "Signals are analytical prompts for review, not proof of misconduct or confirmed financial loss. "
        "Comparisons are limited to the fields and context recorded in the uploaded data."
    )
    st.stop()


# Geographic coverage is useful in both PO-led and aggregate procurement workspaces.
location_dimensions = (w.get("log") or {}).get("location_dimensions", {})
if location_dimensions:
    st.markdown("### Geographic procurement coverage")
    for dataset_name, dimensions in location_dimensions.items():
        if not dimensions:
            continue
        st.markdown(f"**{dataset_name.replace('_', ' ').title()}**")
        geo_rows = []
        for dimension in ("country", "state", "region", "city"):
            item = dimensions.get(dimension)
            if item:
                geo_rows.append({
                    "Geography": dimension.title(),
                    "Source column": item.get("source_column"),
                    "Distinct locations": item.get("distinct_values"),
                    "Records covered": item.get("observations"),
                    "Coverage": f"{item.get('coverage', 0) * 100:.1f}%",
                    "Missing": item.get("missing_values"),
                })
        if geo_rows:
            st.dataframe(pd.DataFrame(geo_rows), hide_index=True, use_container_width=True)
        for dimension in ("country", "state"):
            item = dimensions.get(dimension)
            if item and item.get("top_values"):
                st.markdown(f"**Top {dimension} locations · {dataset_name.replace('_', ' ')}**")
                st.dataframe(
                    pd.DataFrame(item["top_values"]).rename(
                        columns={"value": dimension.title(), "records": "Records"}
                    ),
                    hide_index=True, use_container_width=True,
                )


# =========================================================
# 4. EXECUTIVE PROCUREMENT SUMMARY
# =========================================================

from seepsight.dashboard_metrics import compute_executive_metrics

metrics = compute_executive_metrics(mo, f, evidence)
spend = metrics["spend_reviewed"] or 0
exposure = metrics["potential_exposure"] or 0
issue_count = metrics["issue_groups"]
held_value = metrics["orders_awaiting_attention"] or 0
total_transactions = metrics["transactions_reviewed"]
affected_transactions = metrics["transactions_with_issues"]
issue_rate = metrics["issue_rate"]

st.markdown('<div class="sp-section-kicker">Executive summary</div>', unsafe_allow_html=True)
st.markdown("### Procurement health at a glance")

if total_transactions is None:
    st.warning(f"{ui.evidence_status_message('unavailable', 'Transaction volume')} Re-run the review to calculate a reliable transaction count.")
elif affected_transactions is None:
    st.warning(
        f"{total_transactions:,} transactions were reviewed and {issue_count:,} issue groups were identified, "
        "but the supporting order-level evidence is unavailable. The affected-transaction count is not estimated."
    )
elif issue_count:
    st.error(
        f"Attention required · {affected_transactions:,} of {total_transactions:,} transactions "
        f"({issue_rate:.1f}%) are linked to findings across {issue_count:,} issue groups."
    )
else:
    run_log = w.get("log", {}) or {}
    detector_status = run_log.get("detectors", {}) or {}
    incomplete = any(str(value).lower() != "ready" for value in detector_status.values())
    if incomplete or not detector_status:
        st.warning("No findings are currently recorded, but detector coverage is incomplete or unverified.")
    else:
        st.success(f"No qualifying issues were detected in {total_transactions:,} transactions by the checks that completed.")

# Three executive measures per row; the layout remains readable on mobile.
kpi_row_one = st.columns(3, gap="medium")
kpi_row_two = st.columns(3, gap="medium")

kpi_row_one[0].metric(
    "Transactions reviewed",
    f"{total_transactions:,}" if total_transactions is not None else "Not available",
    help="Unique purchase-order transactions represented in the monthly procurement ledger.",
)
kpi_row_one[1].metric(
    "Transactions with issues",
    f"{affected_transactions:,}" if affected_transactions is not None else "Not available",
    help="Unique purchase orders appearing in issue evidence. A purchase order is counted once even if it supports multiple findings.",
)
kpi_row_one[2].metric(
    "Issue groups",
    f"{issue_count:,}",
    help="Distinct finding groups by discrepancy type and supplier. This is not the number of affected purchase orders.",
)
kpi_row_two[0].metric(
    "Potential financial exposure",
    display_amount(exposure),
    help="Identified discrepancy exposure for investigation, not a confirmed loss.",
)
kpi_row_two[1].metric(
    "Purchasing value reviewed",
    display_amount(spend),
    help="Total purchase-order value represented in the connected records.",
)
kpi_row_two[2].metric(
    "Issue rate",
    f"{issue_rate:.1f}%" if issue_rate is not None else "Not available",
    help="Share of reviewed transactions linked to at least one finding.",
)

st.caption(
    f"Orders awaiting attention: {display_amount(held_value)}. "
    "Financial exposure and held order value are separate measures and should not be added together."
)

with st.expander("Understand potential financial exposure", expanded=bool(exposure == 0 and issue_count)):
    exposure_summary = metrics["exposure_summary"]
    exposure_breakdown = metrics["exposure_breakdown"]
    if exposure_summary["groups_with_positive_exposure"]:
        st.write(
            f"{exposure_summary['groups_with_positive_exposure']:,} finding group(s) "
            f"have a positive recorded monetary amount."
        )
    else:
        st.warning(
            "No positive monetary amount is recorded against the current finding groups. "
            "This does not mean the findings have no financial impact: some are operational "
            "or data-quality issues, while others may need invoice, receipt, quantity, unit, "
            "currency or valuation evidence before they can be quantified."
        )
    st.caption(
        f"{exposure_summary['groups_without_positive_exposure']:,} finding group(s) "
        "have no positive exposure amount recorded. See the breakdown to distinguish "
        "finding types; do not interpret this count as confirmed zero loss."
    )
    if metrics.get("value_for_review") is not None and metrics["value_for_review"] > 0:
        st.metric(
            "Recorded purchase value of defective goods for review",
            display_amount(metrics["value_for_review"]),
            help=(
                "Recorded PO unit price multiplied by valid defective units. "
                "This is a review value, not confirmed loss, because rejection, "
                "payment, replacement and supplier credit outcomes are not established."
            ),
        )
        st.caption(
            "This quality-related review value is shown separately and is not added "
            "to potential financial exposure."
        )
    if not exposure_breakdown.empty:
        display_exposure = exposure_breakdown.rename(columns={
            "finding_type": "Finding type",
            "finding_groups": "Finding groups",
            "groups_with_positive_exposure": "Groups with positive exposure",
            "groups_without_positive_exposure": "Groups without positive exposure",
            "potential_exposure": "Recorded potential exposure",
        })
        st.dataframe(display_exposure, hide_index=True, use_container_width=True)
    st.caption(
        "Amounts are evidence-based review estimates, not confirmed losses or recovered cash. "
        "Operational findings are not assigned invented monetary values."
    )


# =========================================================
# 5. PURCHASING ACTIVITY CHARTS
# =========================================================

st.markdown('<div class="sp-section-kicker">Spend and activity</div>', unsafe_allow_html=True)
st.markdown("### Purchasing performance")

trend_granularity = st.radio(
    "Trend time view", ["Monthly", "Yearly"],
    horizontal=True, key="overview_trend_granularity",
)
trend_data = temporal_analytics.aggregate_time_granularity(mo, trend_granularity)

left, right = st.columns(2, gap="large")

with left:
    with st.container(border=True):
        st.markdown(f"**{trend_granularity} purchasing spend**")
        if not trend_data.empty and {"po_month", "spend"}.issubset(trend_data.columns):
            spend_chart = trend_data[["po_month", "spend"]].copy()
            spend_chart["spend"] = pd.to_numeric(spend_chart["spend"], errors="coerce")
            spend_chart = spend_chart.dropna(subset=["spend"]).sort_values("po_month")
            if not spend_chart.empty:
                st.line_chart(
                    spend_chart.set_index("po_month")[["spend"]],
                    height=250,
                    color="#47796B",
                )
                st.caption(f"Total reviewed across available periods: {ui.money(cur, spend)}")
            else:
                st.caption(ui.evidence_status_message("not_recorded", "Spend values"))
        else:
            st.caption(ui.evidence_status_message("unavailable", "Spend trend records"))

with right:
    with st.container(border=True):
        st.markdown(f"**{trend_granularity} purchase orders**")
        if not trend_data.empty and {"po_month", "orders"}.issubset(trend_data.columns):
            orders_chart = trend_data[["po_month", "orders"]].copy()
            orders_chart["orders"] = pd.to_numeric(orders_chart["orders"], errors="coerce")
            orders_chart = orders_chart.dropna(subset=["orders"]).sort_values("po_month")
            if not orders_chart.empty:
                st.line_chart(
                    orders_chart.set_index("po_month")[["orders"]],
                    height=250,
                    color="#D18A58",
                )
                st.caption(f"{int(orders_chart['orders'].sum()):,} orders represented in the {trend_granularity.casefold()} trend.")
            else:
                st.caption(ui.evidence_status_message("not_recorded", "Purchase-order counts"))
        else:
            st.caption(ui.evidence_status_message("unavailable", "Purchase-order trend records"))


# =========================================================
# 6. COMMODITY BUYING PRICE INTELLIGENCE
# =========================================================

commodity = w.get("commodity_month")
if not isinstance(commodity, pd.DataFrame):
    commodity = pd.DataFrame()

st.markdown('<div class="sp-section-kicker">Commodity intelligence</div>', unsafe_allow_html=True)
st.markdown("### Recorded commodity buying prices")
st.caption(
    "Track the prices recorded in your own purchase orders. These are historical company buying prices, "
    "not live market quotations or external market benchmarks."
)

if not commodity.empty and {"product", "po_month", "avg_po_unit_price", "unit_of_measure"}.issubset(commodity.columns):
    price_data = commodity.copy()
    price_data["avg_po_unit_price"] = pd.to_numeric(price_data["avg_po_unit_price"], errors="coerce")
    price_data = price_data.dropna(subset=["product", "po_month", "avg_po_unit_price"])
    price_data = price_data[price_data["avg_po_unit_price"] > 0]
    if not price_data.empty:
        products = sorted(price_data["product"].astype(str).unique())
        selected_product = st.selectbox("Commodity or product", products, key="overview_commodity_product")
        product_data = price_data[price_data["product"].astype(str) == selected_product].copy()
        units = sorted(product_data["unit_of_measure"].fillna("Not recorded").astype(str).unique())
        selected_unit = st.selectbox("Unit of measure", units, key="overview_commodity_unit")
        product_data = product_data[product_data["unit_of_measure"].fillna("Not recorded").astype(str) == selected_unit]
        if "branch" in product_data.columns and product_data["branch"].notna().any():
            locations = sorted(product_data["branch"].dropna().astype(str).unique())
            selected_location = st.selectbox(
                "Location", ["All available locations", *locations],
                key="overview_commodity_location",
            )
            if selected_location != "All available locations":
                product_data = product_data[product_data["branch"].astype(str) == selected_location]
        if "ordered_qty" in product_data.columns:
            product_data["ordered_qty"] = pd.to_numeric(product_data["ordered_qty"], errors="coerce")
            weighted = product_data.dropna(subset=["ordered_qty"])
            weighted = weighted[weighted["ordered_qty"] > 0]
        else:
            weighted = pd.DataFrame()
        # Apply the same monthly/yearly view to commodity prices as to spend and order trends.
        product_data = product_data.copy()
        product_data["_period_date"] = pd.to_datetime(
            product_data["po_month"].astype(str), errors="coerce"
        )
        product_data = product_data.dropna(subset=["_period_date"])
        if trend_granularity == "Yearly":
            product_data["_trend_period"] = product_data["_period_date"].dt.year.astype(str)
        else:
            product_data["_trend_period"] = product_data["_period_date"].dt.strftime("%Y-%m")

        if not product_data.empty and "ordered_qty" in product_data.columns:
            product_data["ordered_qty"] = pd.to_numeric(product_data["ordered_qty"], errors="coerce")
            weighted = product_data.dropna(subset=["ordered_qty"])
            weighted = weighted[weighted["ordered_qty"] > 0]
        else:
            weighted = pd.DataFrame()
        if not weighted.empty:
            weighted = weighted.assign(
                _weighted_price=weighted["avg_po_unit_price"] * weighted["ordered_qty"]
            )
            price_trend = (
                weighted.groupby("_trend_period", as_index=False)
                .agg(_weighted_price=("_weighted_price", "sum"), _quantity=("ordered_qty", "sum"))
            )
            price_trend["avg_po_unit_price"] = price_trend["_weighted_price"] / price_trend["_quantity"]
            price_trend = price_trend[["_trend_period", "avg_po_unit_price"]].sort_values("_trend_period")
        else:
            price_trend = (
                product_data.groupby("_trend_period", as_index=False)["avg_po_unit_price"]
                .mean()
                .sort_values("_trend_period")
            )
        if not price_trend.empty:
            st.line_chart(
                price_trend.set_index("_trend_period")[["avg_po_unit_price"]],
                height=260,
            )
            latest = price_trend.iloc[-1]
            st.metric(
                f"Latest recorded average price ({selected_unit})",
                f"{cur} {latest['avg_po_unit_price']:,.2f}",
            )
            st.caption(
                f"{trend_granularity} weighted average prices are calculated from the available "
                "product records. Compare like-for-like units and locations before drawing conclusions."
            )
        else:
            st.info("No comparable price observations are available for this selection.")
    else:
        st.info(ui.evidence_status_message("not_recorded", "Valid unit-price observations"))
else:
    st.info(
        "Commodity price trends are not available in this analysis. "
        "Connect records with product, purchase month, unit of measure and purchase price fields."
    )


# =========================================================
# 6. BUDGET AND INVENTORY VISIBILITY
# =========================================================

supplemental = w.get("supplemental_tables")
supplemental = supplemental if isinstance(supplemental, dict) else {}

st.markdown("### Budget oversight")
budgets = supplemental.get("budgets")
if isinstance(budgets, pd.DataFrame) and not budgets.empty:
    budget_data = budgets.copy()
    if "budget_status" in budget_data.columns:
        status = budget_data["budget_status"].fillna("").astype(str).str.strip().str.casefold()
        budget_data = budget_data[status.isin(["approved", "active"])]
    else:
        budget_data = pd.DataFrame()
    if "currency" in budget_data.columns:
        budget_data = budget_data[
            budget_data["currency"].fillna("").astype(str).str.upper() == str(cur).upper()
        ]
    if {"budget_amount", "period_start", "period_end"}.issubset(budget_data.columns):
        budget_data["budget_amount"] = pd.to_numeric(budget_data["budget_amount"], errors="coerce")
        budget_data = budget_data.dropna(subset=["budget_amount", "period_start", "period_end"])
        budget_data = budget_data[budget_data["budget_amount"] > 0]
    else:
        budget_data = pd.DataFrame()
    if not budget_data.empty:
        total_budget = float(budget_data["budget_amount"].sum())
        st.metric(f"Approved budget recorded ({cur})", f"{total_budget:,.2f}")
        st.caption(
            f"{len(budget_data):,} approved/active budget record(s). "
            "This is allocated budget, not remaining budget or utilisation; purchase commitments "
            "are not yet reconciled to budget periods and cost centres in this dashboard."
        )
        display_cols = [
            col for col in ("budget_id", "department", "category", "branch_id",
                            "period_start", "period_end", "budget_amount", "currency")
            if col in budget_data.columns
        ]
        st.dataframe(budget_data[display_cols], hide_index=True, width="stretch")
    else:
        st.info("Budget records were uploaded, but approved status, amount, period or matching currency is incomplete.")
else:
    st.info("No budget dataset is available in this company's saved analysis.")

st.markdown("### Inventory and stock position")
inventory = supplemental.get("inventory")
if isinstance(inventory, pd.DataFrame) and not inventory.empty:
    stock = inventory.copy()
    required_stock = {"product_id", "stock_on_hand", "reorder_level"}
    if required_stock.issubset(stock.columns):
        stock["stock_on_hand"] = pd.to_numeric(stock["stock_on_hand"], errors="coerce")
        stock["reorder_level"] = pd.to_numeric(stock["reorder_level"], errors="coerce")
        stock = stock.dropna(subset=["stock_on_hand", "reorder_level"])
        if "as_of_date" in stock.columns:
            stock["_snapshot_date"] = pd.to_datetime(stock["as_of_date"], errors="coerce")
            group_keys = [
                col for col in ("product_id", "branch_id", "warehouse")
                if col in stock.columns
            ]
            if group_keys and stock["_snapshot_date"].notna().any():
                stock = stock.sort_values("_snapshot_date", na_position="first").drop_duplicates(group_keys, keep="last")
        if not stock.empty:
            low_stock = stock[stock["stock_on_hand"] <= stock["reorder_level"]]
            col1, col2 = st.columns(2)
            col1.metric("Stock records reviewed", f"{len(stock):,}")
            col2.metric("At or below reorder level", f"{len(low_stock):,}")
            display_cols = [
                col for col in ("product_id", "sku", "branch_id", "warehouse",
                                "stock_on_hand", "reorder_level", "as_of_date", "stock_status")
                if col in stock.columns
            ]
            st.dataframe(stock[display_cols], hide_index=True, width="stretch")
            st.caption(
                "Reorder flags compare recorded stock-on-hand with the supplied reorder level. "
                "They are only as current as the inventory snapshot date."
            )
        else:
            st.info("Inventory records are present, but stock-on-hand or reorder-level values are incomplete.")
    else:
        st.info("Inventory data needs product ID, stock-on-hand and reorder-level fields before stock risk can be assessed.")
else:
    st.info("No inventory dataset is available in this company's saved analysis.")


# =========================================================
# 6. DELIVERY AND APPROVAL PERFORMANCE
# =========================================================

st.markdown("### Delivery and approval performance")
delivery_col, approval_col = st.columns(2, gap="large")

with delivery_col:
    with st.container(border=True):
        st.markdown("**Average delivery delay**")
        if not mo.empty and {"po_month", "avg_days_late"}.issubset(mo.columns):
            delivery = mo[["po_month", "avg_days_late"]].copy()
            delivery["avg_days_late"] = pd.to_numeric(delivery["avg_days_late"], errors="coerce")
            delivery = delivery.dropna(subset=["avg_days_late"]).sort_values("po_month")
            if not delivery.empty:
                st.line_chart(
                    delivery.set_index("po_month")[["avg_days_late"]],
                    height=230,
                    color="#C94B45",
                )
                st.caption("Average days late by purchase-order month.")
            else:
                st.caption(ui.evidence_status_message("not_recorded", "Delivery-delay values"))
        else:
            st.caption(ui.evidence_status_message("unavailable", "Delivery trend records"))

with approval_col:
    with st.container(border=True):
        st.markdown("**Average approval turnaround**")
        if not mo.empty and {"po_month", "avg_approval_days"}.issubset(mo.columns):
            approval = mo[["po_month", "avg_approval_days"]].copy()
            approval["avg_approval_days"] = pd.to_numeric(approval["avg_approval_days"], errors="coerce")
            approval = approval.dropna(subset=["avg_approval_days"]).sort_values("po_month")
            if not approval.empty:
                st.line_chart(
                    approval.set_index("po_month")[["avg_approval_days"]],
                    height=230,
                    color="#D18A58",
                )
                st.caption("Average elapsed approval days by purchase-order month.")
            else:
                st.caption(ui.evidence_status_message("not_recorded", "Approval-turnaround values"))
        else:
            st.caption(ui.evidence_status_message("unavailable", "Approval trend records"))


# =========================================================
# 7. SUPPLIER EXPOSURE AND FINDINGS MIX
# =========================================================

st.markdown('<div class="sp-section-kicker">Where to focus</div>', unsafe_allow_html=True)
st.markdown("### Exposure and findings")

supplier_col, finding_col = st.columns(2, gap="large")

with supplier_col:
    with st.container(border=True):
        st.markdown("**Potential exposure by supplier**")
        if (
            not supplier_exposure.empty
            and {"supplier", "total"}.issubset(supplier_exposure.columns)
        ):
            supplier_chart = supplier_exposure[["supplier", "total"]].copy()
            supplier_chart["total"] = pd.to_numeric(supplier_chart["total"], errors="coerce")
            supplier_chart = supplier_chart.dropna(subset=["total"])
            supplier_chart = supplier_chart[supplier_chart["total"] > 0].sort_values(
                "total", ascending=False
            ).head(8)
            if not supplier_chart.empty:
                st.bar_chart(
                    supplier_chart.set_index("supplier")[["total"]],
                    height=250,
                    color="#C94B45",
                    horizontal=True,
                )
                st.caption("Highest supplier exposure from identified discrepancy evidence.")
            else:
                st.caption("No supplier exposure values are currently available.")
        else:
            st.caption("Supplier-level exposure is not available in the connected records.")

with finding_col:
    with st.container(border=True):
        st.markdown("**Findings by type**")
        if not f.empty and "finding_type" in f.columns:
            finding_mix = (
                f["finding_type"].fillna("Other").astype(str)
                .value_counts()
                .rename_axis("finding_type")
                .reset_index(name="findings")
            )
            st.bar_chart(
                finding_mix.set_index("finding_type")[["findings"]],
                height=250,
                color="#C94B45",
                horizontal=True,
            )
            st.caption("Count of findings by discrepancy type.")
        else:
            st.caption("There are no findings to break down by type.")


# =========================================================
# 8. PRIORITY FINDINGS
# =========================================================

st.markdown('<div class="sp-section-kicker">Recommended attention</div>', unsafe_allow_html=True)
st.markdown("### Priority findings")

if f.empty:
    run_log = w.get("log", {}) or {}
    detector_status = run_log.get("detectors", {}) or {}
    skipped = {
        name: status for name, status in detector_status.items()
        if str(status).lower() != "ready"
    }

    if skipped:
        st.warning(
            "No findings are currently displayed, but this is an incomplete review "
            "because some checks could not run. See Findings for the missing data or mappings."
        )
        for name, status in skipped.items():
            st.caption(f"{name}: {status}")
    elif detector_status:
        st.info(
            "No qualifying discrepancies were identified by the checks that completed. "
            "This does not rule out issues outside the available data."
        )
    else:
        st.warning(
            "No findings are available. Detector coverage was not recorded. "
            "Reconnect or reanalyse the data before treating this as a clear result."
        )
else:
    rank = {"High": 0, "Medium": 1, "Low": 2}
    ordered = f.copy()
    ordered["_priority"] = (
        ordered["severity"].map(rank).fillna(3)
        if "severity" in ordered.columns else 3
    )
    exposure_column = (
        "identified_exposure" if "identified_exposure" in ordered.columns
        else "leakage" if "leakage" in ordered.columns
        else None
    )
    ordered["_exposure"] = (
        pd.to_numeric(ordered[exposure_column], errors="coerce").fillna(0).clip(lower=0)
        if exposure_column else 0
    )
    ordered = ordered.sort_values(["_priority", "_exposure"], ascending=[True, False])

    for _, row in ordered.head(5).iterrows():
        severity = str(row.get("severity", "Low"))
        kind = ui.SEV_KIND.get(severity, "blue")
        label = ui.SEV_LABEL.get(severity, "Review")
        finding_id = row.get("finding_id")

        if finding_id is not None and "finding_id" in evidence.columns:
            ev = evidence[evidence["finding_id"] == finding_id]
        else:
            ev = pd.DataFrame()

        with st.container(border=True):
            detail_col, action_col = st.columns([6, 1])
            detail_col.markdown(
                f"{ui.chip(label, kind)} &nbsp; **{plain.title(row)}**",
                unsafe_allow_html=True,
            )
            detail_col.write(plain.what_we_found(row, ev, cur))
            if action_col.button("Review", key=f"open_{finding_id}"):
                st.session_state["selected"] = finding_id
                st.switch_page("pages/findings.py")

st.page_link(
    "pages/findings.py",
    label="View all findings and supporting evidence",
    icon=":material/arrow_forward:",
)


# =========================================================
# 9. PROCUREMENT RISK SIGNALS
# =========================================================

with st.expander("Procurement risk signals"):
    st.caption(
        "These are orders flagged for further review. "
        "A risk signal is not proof of wrongdoing or a confirmed loss."
    )
    if risk.empty:
        st.write("No procurement risk signals are currently available.")
    else:
        display = pd.DataFrame()
        if "po_id" in risk.columns:
            display["Order number"] = risk["po_id"]
        if "entity" in risk.columns:
            display["Supplier"] = risk["entity"]
        if "risk_score" in risk.columns:
            display["Risk level"] = risk["risk_score"].map(plain.warning_level)
        if "key_drivers" in risk.columns:
            display["Why it was flagged"] = risk["key_drivers"].map(plain.driver_text)
        if not display.empty:
            st.dataframe(display, hide_index=True, width="stretch")
        else:
            st.caption("Risk records are available, but expected display fields were not found.")


# =========================================================
# 10. ANALYSIS CONTEXT
# =========================================================

with st.expander("About this procurement analysis"):
    st.write(
        "Seepsight analyses the procurement records connected to your company. "
        "Findings and risk signals support human review and informed business decisions."
    )
    st.write(
        "Potential financial exposure should not be interpreted as a confirmed loss "
        "until the underlying transactions and supporting evidence have been checked."
    )
    st.caption(
        "The analysis reflects the records available to Seepsight at the time of processing."
    )
