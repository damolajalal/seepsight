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

# Universal datasets (including aggregate, institutional and market datasets) do
# not necessarily contain purchase orders. Render their available evidence
# directly instead of feeding empty PO-ledger tables into the legacy views.
universal_analysis = (w.get("log") or {}).get("universal_analysis")
if isinstance(universal_analysis, dict):
    profiles = universal_analysis.get("datasets", {})
    profiles = profiles if isinstance(profiles, dict) else {}
    insights = universal_analysis.get("insights", [])
    insights = insights if isinstance(insights, list) else []
    raw_sources = {
        name: value.copy()
        for name, value in supplemental.items()
        if isinstance(value, pd.DataFrame) and not value.empty
    }

    def universal_profile_table(profile, key):
        values = profile.get(key, {})
        if not isinstance(values, dict) or not values:
            return pd.DataFrame()
        return pd.DataFrame([
            {
                "Source indicator": field,
                "Procurement domains": ", ".join(stats.get("semantic_families", [])),
                **stats,
            }
            for field, stats in values.items()
        ])

    def render_source_checks():
        checks = [
            {"Dataset": name, **item}
            for name, profile in profiles.items()
            for item in (profile.get("source_checks", []) or [])
            if isinstance(item, dict)
        ]
        outliers = [
            {"Dataset": name, **item}
            for name, profile in profiles.items()
            for item in (profile.get("source_outliers", []) or [])
            if isinstance(item, dict)
        ]
        if checks:
            st.markdown("**Data validation signals**")
            st.dataframe(pd.DataFrame(checks), hide_index=True, use_container_width=True)
        if outliers:
            st.markdown("**Statistical outliers — review prompts, not proof of misconduct**")
            st.dataframe(pd.DataFrame(outliers), hide_index=True, use_container_width=True)
        if not checks and not outliers:
            st.info("No source validation or statistical outlier signals were produced from the available indicators.")

    with tabs[0]:
        st.markdown("### Universal procurement intelligence")
        st.info(
            "This dataset does not provide a conventional purchase-order ledger. "
            "Seepsight is showing the indicators and checks supported by the supplied source; "
            "purchase-order counts and transaction-level financial exposure are not inferred."
        )
        k1, k2, k3 = st.columns(3)
        k1.metric("Records analysed", f"{int(universal_analysis.get('record_count', 0) or 0):,}")
        k2.metric("Dataset types", f"{int(universal_analysis.get('dataset_count', len(profiles)) or 0):,}")
        k3.metric("Signals to review", f"{len(insights):,}")
        if insights:
            st.markdown("#### Evidence-based insights")
            st.dataframe(pd.DataFrame(insights), hide_index=True, use_container_width=True)
        else:
            st.caption("No findings were generated from the available evidence. Checks requiring absent fields were not treated as passed.")
        st.markdown("#### Source coverage")
        coverage_rows = [
            {"Dataset": name.replace("_", " ").title(), "Records": int(profile.get("rows", 0) or 0),
             "Source columns": len(profile.get("columns", []) or []),
             "Numeric indicators": len(profile.get("source_numeric", {}) or {})}
            for name, profile in profiles.items() if isinstance(profile, dict)
        ]
        if coverage_rows:
            st.dataframe(pd.DataFrame(coverage_rows), hide_index=True, use_container_width=True)
        for name, profile in profiles.items():
            if not isinstance(profile, dict):
                continue
            with st.expander(f"{name.replace('_', ' ').title()} — source indicators"):
                numeric = universal_profile_table(profile, "source_numeric")
                if not numeric.empty:
                    st.dataframe(numeric, hide_index=True, use_container_width=True)
                else:
                    st.caption("No numeric source indicators were available for profiling.")
                geography = profile.get("location_dimensions", {})
                if geography:
                    geo_rows = [
                        {"Dimension": dim.title(), **details}
                        for dim, details in geography.items() if isinstance(details, dict)
                    ]
                    if geo_rows:
                        st.dataframe(pd.DataFrame(geo_rows), hide_index=True, use_container_width=True)

    with tabs[1]:
        st.markdown("### Trends and changes over time")
        trend_options = []
        for name, data in raw_sources.items():
            date_cols = [c for c in data.columns if any(token in str(c).casefold() for token in ("date", "year", "period", "month"))]
            numeric_cols = [c for c in data.select_dtypes(include="number").columns]
            if date_cols and numeric_cols:
                trend_options.append((name, data, date_cols, numeric_cols))
        if not trend_options:
            st.info("A defensible time trend requires a source time/period field and comparable numeric observations in the underlying records. The current stored profiles do not provide both.")
        else:
            for name, data, date_cols, numeric_cols in trend_options:
                with st.expander(name.replace("_", " ").title(), expanded=True):
                    date_col = st.selectbox("Time field", date_cols, key=f"universal_trend_date_{name}")
                    metric_options = [column for column in numeric_cols if column != date_col]
                    if not metric_options:
                        st.info("This source has a time field but no separate numeric indicator to trend.")
                        continue
                    metric_col = st.selectbox("Indicator", metric_options, key=f"universal_trend_metric_{name}")
                    trend = data[[date_col, metric_col]].copy()
                    trend[metric_col] = pd.to_numeric(trend[metric_col], errors="coerce")
                    trend["_period"] = trend[date_col].astype("string").str.strip()
                    trend = trend.dropna(subset=[metric_col, "_period"])
                    trend = trend.groupby("_period")[metric_col].agg(Observations="count", Average="mean", Total="sum").reset_index()
                    if trend.empty:
                        st.caption("No comparable observations remain after cleaning the selected fields.")
                    else:
                        st.dataframe(trend, hide_index=True, use_container_width=True)

    with tabs[2]:
        st.markdown("### Issues and data-quality signals")
        if insights:
            st.dataframe(pd.DataFrame(insights), hide_index=True, use_container_width=True)
        else:
            st.info("No evidence-based issue signals are available.")
        render_source_checks()

    with tabs[3]:
        st.markdown("### Commodity and category intelligence")
        category_terms = ("commodity", "category", "product", "item", "goods", "service", "works")
        found = False
        for name, data in raw_sources.items():
            columns = [c for c in data.columns if any(term in str(c).casefold() for term in category_terms)]
            if columns:
                found = True
                with st.expander(name.replace("_", " ").title(), expanded=True):
                    st.dataframe(data[columns].drop_duplicates().head(500), hide_index=True, use_container_width=True)
        if not found:
            st.info("No explicit commodity, product, item or procurement-category field was available. Seepsight will not infer commodity rankings from unrelated indicators.")

    with tabs[4]:
        st.markdown("### Supplier intelligence")
        supplier_terms = ("supplier", "vendor", "bidder", "contractor", "provider")
        found = False
        for name, data in raw_sources.items():
            columns = [c for c in data.columns if any(term in str(c).casefold() for term in supplier_terms)]
            if columns:
                found = True
                with st.expander(name.replace("_", " ").title(), expanded=True):
                    st.dataframe(data[columns].drop_duplicates().head(500), hide_index=True, use_container_width=True)
        if not found:
            st.info("The supplied data does not contain identifiable supplier/vendor-level records. Supplier-level scoring and concentration analysis therefore cannot be calculated.")

    with tabs[5]:
        st.markdown("### Market and benchmark intelligence")
        if not market_prices.empty:
            st.dataframe(market_prices, hide_index=True, use_container_width=True)
        else:
            st.info("No separate market-price or benchmark reference table is connected. Historical or aggregate indicators are not presented as live market prices.")

    with tabs[6]:
        st.markdown("### Financial indicators")
        st.info(
            "Aggregate procurement expenditure and contract-value indicators describe the source dataset. "
            "They are not transaction-level overpayments, recoverable amounts or confirmed losses."
        )
        financial_terms = ("amount", "value", "spend", "expenditure", "budget", "cost", "price", "saving")
        shown = False
        for name, profile in profiles.items():
            if not isinstance(profile, dict):
                continue
            numeric = profile.get("source_numeric", {})
            selected = {field: stats for field, stats in numeric.items()
                        if any(term in str(field).casefold() for term in financial_terms)}
            if selected:
                shown = True
                st.markdown(f"**{name.replace('_', ' ').title()}**")
                st.dataframe(pd.DataFrame([{"Source indicator": field, **stats} for field, stats in selected.items()]),
                             hide_index=True, use_container_width=True)
        if not shown:
            st.caption("No clearly labelled financial indicators were recognised in the source columns.")


        contract_reviews = universal_analysis.get("contract_payment_reviews", [])
        if contract_reviews:
            st.markdown("#### Contract-to-payment reconciliation")
            st.warning("These are review signals, not confirmed overpayments or financial losses.")
            st.dataframe(pd.DataFrame(contract_reviews), hide_index=True, use_container_width=True)
        elif "contracts" in profiles and "payments" in profiles:
            st.caption("No payment amount exceeded an unambiguous recorded contract value under the available exact-ID and same-currency checks.")
    with tabs[7]:
        st.markdown("### Procurement relationships")
        st.info("Relationship analysis is shown only where the source contains explicit linked entities or keys.")
        detected_links = universal_analysis.get("relationships", {})
        if isinstance(detected_links, dict) and detected_links:
            st.markdown("#### Cross-dataset identifier coverage")
            st.caption("Candidate links are based on shared identifier column names and matching values. They are not automatically joined.")
            st.dataframe(
                pd.DataFrame([
                    {"Candidate relationship": key, **value}
                    for key, value in detected_links.items()
                ]),
                hide_index=True,
                use_container_width=True,
            )
        else:
            st.caption("No shared identifier relationships were detected across the supplied tables.")
        relationship_terms = ("supplier", "vendor", "contract", "tender", "bid", "country", "region", "category", "product")
        found = False
        for name, data in raw_sources.items():
            columns = [c for c in data.columns if any(term in str(c).casefold() for term in relationship_terms)]
            if len(columns) >= 2:
                found = True
                with st.expander(name.replace("_", " ").title()):
                    st.dataframe(data[columns].drop_duplicates().head(500), hide_index=True, use_container_width=True)
        if not found:
            st.caption("No multi-entity relationship fields were available in the stored source tables.")

        st.markdown("### Categorical relationship discovery")
        relationship_found = False
        for name, profile in profiles.items():
            relationships = profile.get("categorical_relationships", []) if isinstance(profile, dict) else []
            if relationships:
                relationship_found = True
                with st.expander(f"{name.replace('_', ' ').title()} — categorical relationships", expanded=True):
                    st.dataframe(pd.DataFrame(relationships), hide_index=True, use_container_width=True)
        if not relationship_found:
            st.caption("No suitable low-cardinality categorical pairs were available. Identifier-like and near-unique columns are excluded.")

        st.markdown("### Comparisons across available dimensions")
        comparison_found = False
        for name, profile in profiles.items():
            comparisons = profile.get("dimension_comparisons", {}) if isinstance(profile, dict) else {}
            if not isinstance(comparisons, dict) or not comparisons:
                continue
            comparison_found = True
            with st.expander(f"{name.replace('_', ' ').title()} — grouped indicators", expanded=True):
                dimension = st.selectbox(
                    "Compare by dimension",
                    list(comparisons),
                    key=f"universal_comparison_dimension_{name}",
                )
                rows = comparisons.get(dimension, [])
                if rows:
                    st.dataframe(
                        pd.DataFrame(rows),
                        hide_index=True,
                        use_container_width=True,
                    )
                else:
                    st.caption("No grouped numeric observations were available for this dimension.")
        if not comparison_found:
            st.caption(
                "No suitable low-cardinality comparison dimensions were detected. "
                "Identifier-like and near-unique columns are excluded to avoid misleading group comparisons."
            )
    st.stop()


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
