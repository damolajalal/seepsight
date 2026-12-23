"""Evidence-backed comparison of a supplier quote with company price history."""
from datetime import date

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
    st.warning("Best Price Check is disabled in the read-only demo workspace. Switch to your company workspace to use company price records.")
    st.stop()

result_key = f"best_price_last_result_{company_id}"

ui.page_header(
    "Best Price Check",
    "Compare a new supplier quote with your company's recorded purchase prices.",
)
st.caption(
    "Comparisons use your own historical evidence. Currency and unit must match exactly; "
    "no market price or conversion is assumed."
)

with st.expander("Record a historical price", expanded=False):
    with st.form("best_price_history_form"):
        left, right = st.columns(2)
        with left:
            history_item = st.text_input("Item or commodity", placeholder="e.g. Maize")
            history_unit = st.text_input("Unit", placeholder="e.g. bag")
            history_price = st.text_input("Recorded unit price", placeholder="e.g. 12500.50")
            history_currency = st.text_input("Currency code", value="NGN", max_chars=3)
        with right:
            history_date = st.date_input("Price date", value=date.today())
            history_supplier = st.text_input("Supplier")
            history_market = st.text_input("Market or location")
            history_reference = st.text_input("Source reference (optional)")
        history_source = st.selectbox(
            "Evidence type",
            ["manual", "purchase_order", "supplier_quote", "market_reference"],
            format_func=lambda value: {
                "manual": "Manual record",
                "purchase_order": "Purchase order",
                "supplier_quote": "Supplier quote",
                "market_reference": "Market reference",
            }[value],
        )
        save_history = st.form_submit_button("Save historical price", type="primary")
    if save_history:
        try:
            record_id = firestore_db.save_company_price_record(
                company_id,
                {
                    "item": history_item,
                    "unit": history_unit,
                    "price": history_price,
                    "currency": history_currency,
                    "observed_on": history_date,
                    "supplier": history_supplier,
                    "market": history_market,
                    "source_type": history_source,
                    "source_reference": history_reference,
                },
            )
            st.success(f"Historical price saved. Reference: {record_id}")
        except (ValueError, TypeError, PermissionError) as exc:
            st.error(str(exc))
        except Exception:
            st.error("The historical price could not be saved. Please retry.")

st.markdown("### Check a new quote")
with st.form("best_price_quote_form"):
    col_a, col_b = st.columns(2)
    with col_a:
        quote_item = st.text_input("Item", key="best_price_quote_item")
        quote_unit = st.text_input("Unit", key="best_price_quote_unit")
        quote_price = st.text_input("Supplier's quoted unit price", key="best_price_quote_amount")
    with col_b:
        quote_currency = st.text_input("Currency code", value="NGN", max_chars=3, key="best_price_quote_currency")
        quote_supplier = st.text_input("Supplier", key="best_price_quote_supplier")
        quote_source = st.selectbox(
            "Benchmark evidence type",
            ["purchase_order", "supplier_quote", "market_reference", "manual"],
            format_func=lambda value: value.replace("_", " ").title(),
            help="Compare like with like. Market references, purchase orders and supplier quotes are kept separate.",
        )
    check_quote = st.form_submit_button("Compare quote", type="primary")

if check_quote:
    try:
        history = firestore_db.get_company_price_history(
            company_id,
            item=quote_item,
            currency=quote_currency,
            unit=quote_unit,
            source_type=quote_source,
            limit=2000,
        )
        result = price_intelligence.compare_quote(
            quote_item, quote_unit, quote_currency, quote_price, history,
            supplier=quote_supplier,
            source_type=quote_source,
        )
        st.session_state[result_key] = result
    except (ValueError, TypeError, PermissionError) as exc:
        st.error(str(exc))
    except Exception:
        st.error("Price history could not be retrieved. Please retry.")

result = st.session_state.get(result_key)
if isinstance(result, dict):
    status = result.get("status")
    st.markdown("### Comparison result")
    if status == "high":
        st.error("High — this quote is above the historical comparison range.")
    elif status == "low":
        st.success("Low — this quote is below the historical comparison range.")
    elif status == "fair":
        st.info("Fair — this quote is within the historical comparison range.")
    else:
        st.warning("Insufficient data — there is not enough compatible history to classify this quote.")
    st.write(result.get("reason", ""))
    st.caption("Benchmark source: " + str(result.get("source_type", "all recorded sources")).replace("_", " ").title())
    metric_a, metric_b, metric_c = st.columns(3)
    metric_a.metric("Quoted price", f'{result.get("currency", "")} {result.get("quote_price", "—")}')
    metric_b.metric("Historical median", result.get("historical_median") or "Not available")
    difference = result.get("difference_percent")
    metric_c.metric("Difference from median", f"{difference}%" if difference is not None else "Not available")
    st.caption(
        f'Based on {result.get("historical_record_count", 0)} compatible records. '
        f'Tolerance: {result.get("tolerance_percent", "5")}% above or below the median.'
    )
    evidence = result.get("evidence") or []
    if evidence:
        st.markdown("**Historical evidence used**")
        st.dataframe(pd.DataFrame(evidence), hide_index=True, use_container_width=True)
    else:
        st.caption("No compatible historical evidence was found.")
