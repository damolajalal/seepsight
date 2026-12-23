"""Company goals measured against active procurement evidence."""
import pandas as pd
import streamlit as st

from seepsight import firestore_db, goals_intelligence, ui, workspace


account = st.session_state.get("seepsight_auth", {})
account = account if isinstance(account, dict) else {}
company_id = account.get("company_id")
company_name = str(account.get("company_name") or "").strip()
if not company_id or not company_name:
    st.error("Your company identity could not be confirmed. Please sign in again.")
    st.stop()

active_workspace = st.session_state.get("mine")
if isinstance(active_workspace, dict) and (
    active_workspace.get("demo_mode")
    or str(active_workspace.get("kind", "")).strip().lower() == "demo"
):
    st.warning("Goals are company-scoped and are unavailable in the read-only demo workspace. Switch to your company workspace to create or review company goals.")
    st.stop()

w = workspace.current()
if w.get("demo_mode") or str(w.get("kind", "")).strip().lower() == "demo":
    st.warning(
        "The active workspace is the read-only demo. Switch to a company analysis "
        "before creating or measuring company procurement goals."
    )
    st.stop()

ui.page_header(
    "Goals & Performance",
    "Set measurable procurement targets and track progress against your company's recorded evidence.",
)
st.caption(
    "Current values are derived from the active analysis. Baselines and targets are set by your company. "
    "Unavailable source metrics are shown as unavailable, never as zero."
)

try:
    metrics = goals_intelligence.derive_workspace_metrics(w)
    goals = firestore_db.get_company_goals(company_id)
except Exception:
    st.error("Company goals or current performance data could not be loaded. Please retry.")
    st.stop()

metric_keys = list(goals_intelligence.GOAL_METRICS)
with st.expander("Create a procurement goal", expanded=not bool(goals)):
    with st.form("company_goal_create_form"):
        name = st.text_input("Goal name", placeholder="e.g. Reduce maize purchasing spend")
        metric_key = st.selectbox(
            "What do you want to improve?",
            metric_keys,
            format_func=lambda key: goals_intelligence.GOAL_METRICS[key]["label"],
        )
        definition = goals_intelligence.GOAL_METRICS[metric_key]
        unit = definition["unit"]
        baseline_label = (
            "Baseline unit price" if metric_key == "latest_recorded_unit_price"
            else "Baseline amount" if unit == "amount"
            else "Baseline percentage" if unit == "percent"
            else "Baseline count"
        )
        target_label = (
            "Target unit price" if metric_key == "latest_recorded_unit_price"
            else "Target amount" if unit == "amount"
            else "Target percentage" if unit == "percent"
            else "Target count"
        )
        price_scope = {}
        if metric_key == "latest_recorded_unit_price":
            price_scope["item"] = st.text_input("Item name", placeholder="e.g. Maize")
            price_scope["unit"] = st.text_input("Unit of measure", placeholder="e.g. bag")
            price_scope["currency"] = st.text_input("Currency code", value="NGN", max_chars=3).upper()
            price_scope["source_type"] = st.selectbox(
                "Price record source",
                ["purchase_order", "supplier_quote", "market_reference", "manual"],
                format_func=lambda value: value.replace("_", " ").title(),
            )
            st.caption(
                "This goal tracks the latest recorded price only for this exact item, unit, "
                "currency and source type. It does not claim to be a live market price."
            )
        left, right = st.columns(2)
        with left:
            baseline = st.number_input(baseline_label, min_value=0.0, value=(80.0 if definition["direction"] == "higher" else 100.0), step=1.0)
        with right:
            target = st.number_input(target_label, min_value=0.0, value=90.0, step=1.0)
        st.caption(definition["description"])
        create_goal = st.form_submit_button("Save company goal", type="primary")
    if create_goal:
        try:
            goal_payload = {
                "name": name, "metric": metric_key,
                "baseline": baseline, "target": target,
                **(price_scope if metric_key == "latest_recorded_unit_price" else {}),
            }
            goal_id = firestore_db.save_company_goal(company_id, goal_payload)
            st.success(f"Goal saved. Reference: {goal_id}")
            st.rerun()
        except (ValueError, TypeError, PermissionError) as exc:
            st.error(str(exc))
        except Exception:
            st.error("The goal could not be saved. Please retry.")

if not goals:
    st.info("No company goals have been created yet. Add a goal above to begin tracking progress.")
    st.stop()

st.markdown("### Company goal dashboard")
for goal in goals:
    metric = goals_intelligence.GOAL_METRICS.get(goal.get("metric"), {})
    metric_key = goal.get("metric")
    current = metrics.get(metric_key, {})
    if metric_key == "latest_recorded_unit_price":
        try:
            history_result = firestore_db.get_company_price_history(
                company_id,
                item=goal.get("item"),
                currency=goal.get("currency"),
                unit=goal.get("unit"),
                source_type=goal.get("source_type"),
                limit=2000,
                include_metadata=True,
            )
            current = goals_intelligence.derive_latest_recorded_price(
                history_result.get("records", []),
                goal.get("item"),
                goal.get("unit"),
                goal.get("currency"),
                goal.get("source_type"),
            )
            if history_result.get("truncated"):
                current["evidence"] += " The matching history is truncated; latest record is within the returned 2,000 matching records."
        except Exception:
            current = {
                "value": None, "available": False,
                "evidence": "Company price history could not be loaded.",
            }
    try:
        evaluation = goals_intelligence.evaluate_goal(goal, current.get("value"))
    except (ValueError, TypeError):
        st.warning(f"{goal.get('name', 'Goal')}: saved goal values need review.")
        continue

    with st.container(border=True):
        st.markdown(f"**{goal.get('name', 'Procurement goal')}**")
        st.caption(metric.get("description", "Procurement performance measure"))
        if not evaluation["available"]:
            st.warning("Current performance is unavailable. Connect the relevant source data to measure this goal.")
            st.caption(current.get("evidence", evaluation["reason"]))
            continue

        direction_unit = "%" if metric.get("unit") == "percent" else ""
        if metric_key == "latest_recorded_unit_price":
            direction_unit = f" {goal.get('currency')} / {goal.get('unit')}"
        baseline_value = float(goal["baseline"])
        target_value = float(goal["target"])
        current_value = evaluation["current"]
        col_a, col_b, col_c = st.columns(3)
        col_a.metric("Baseline", f"{baseline_value:,.2f}{direction_unit}")
        col_b.metric("Current", f"{current_value:,.2f}{direction_unit}")
        col_c.metric("Target", f"{target_value:,.2f}{direction_unit}")

        if evaluation["achieved"]:
            st.success("Target achieved")
        else:
            st.progress(evaluation["progress_percent"] / 100)
            st.write(f"**Progress:** {evaluation['progress_percent']:.1f}%")
            st.write(f"**Remaining gap:** {evaluation['gap']:,.2f}{direction_unit}")
        st.caption(current.get("evidence", "Evidence source unavailable."))

st.markdown("### Data coverage")
coverage_rows = [
    {
        "Metric": definition["label"],
        "Current value": (
            "Tracked per saved item goal" if key == "latest_recorded_unit_price"
            else f"{metrics[key]['value']:,.2f}" if metrics[key]["available"]
            else "Unavailable"
        ),
        "Evidence": (
            "Uses the latest company price-history record for each goal's exact item, unit, currency and source type."
            if key == "latest_recorded_unit_price" else metrics[key]["evidence"]
        ),
    }
    for key, definition in goals_intelligence.GOAL_METRICS.items()
]
st.dataframe(pd.DataFrame(coverage_rows), hide_index=True, use_container_width=True)
st.caption(
    "Progress reflects the active analysis and may change when a new analysis is selected. "
    "Goals are saved to the authenticated company account. Verify source coverage before using "
    "these measures for formal performance reporting."
)
