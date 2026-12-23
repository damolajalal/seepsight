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
        history_result = firestore_db.get_company_price_history(
            company_id,
            item=quote_item,
            currency=quote_currency,
            unit=quote_unit,
            source_type=quote_source,
            limit=2000,
            include_metadata=True,
        )
        history = history_result["records"]
        result = price_intelligence.compare_quote(
            quote_item, quote_unit, quote_currency, quote_price, history,
            supplier=quote_supplier,
            source_type=quote_source,
        )
        st.session_state[result_key] = result
        st.session_state[result_key + "_truncated"] = bool(history_result["truncated"])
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
    if st.session_state.get(result_key + "_truncated"):
        st.warning(
            "More than 2,000 compatible records exist. This comparison uses the latest "
            "2,000 records, so the median may not represent your complete price history."
        )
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


st.divider()
st.markdown("### Import price history from an older saved dataset")
st.caption(
    "Use this once for completed company datasets uploaded before automatic PO price history was introduced. "
    "This reads saved normalized rows only; it does not rerun analysis or change findings."
)
try:
    saved_datasets = firestore_db.get_company_datasets(company_id)
    eligible_datasets = [
        dataset for dataset in saved_datasets
        if dataset.get("status") == "complete"
        and dataset.get("records_saved") is True
        and dataset.get("dataset_type") == "orders"
    ]
except Exception:
    eligible_datasets = []
    st.warning("Saved datasets could not be listed. Please retry before running a backfill.")

if not eligible_datasets:
    st.info("No completed, normalized purchase-order datasets are currently available for backfill.")
else:
    dataset_by_id = {str(dataset["id"]): dataset for dataset in eligible_datasets}
    dataset_options = {
        dataset_id: (
            f'{dataset.get("filename") or "Purchase orders"} · '
            f'{int(dataset.get("normalized_record_count", dataset.get("record_count", 0)) or 0):,} rows · '
            f'{dataset_id[:8]}'
        )
        for dataset_id, dataset in dataset_by_id.items()
    }
    known_currencies = {"NGN", "KES", "GHS", "ZAR", "USD", "EUR", "GBP", "TZS", "UGX", "INR"}
    known_currencies.update(
        str(dataset.get("currency") or "").strip().upper()
        for dataset in eligible_datasets
        if len(str(dataset.get("currency") or "").strip()) == 3
        and str(dataset.get("currency") or "").strip().isalpha()
    )
    currency_options = sorted(known_currencies)
    with st.form("price_history_backfill_form"):
        selected_dataset_id = st.selectbox(
            "Completed purchase-order dataset",
            list(dataset_options),
            format_func=lambda value: dataset_options[value],
        )
        selected_metadata = dataset_by_id[selected_dataset_id]
        stored_currency = str(selected_metadata.get("currency") or "").strip().upper()
        currency_index = (
            currency_options.index(stored_currency)
            if stored_currency in currency_options else 0
        )
        selected_currency = st.selectbox(
            "Confirm the currency used in this dataset",
            currency_options,
            index=currency_index,
            help="The saved dataset currency is preselected when available. Confirm the currency actually used in the original upload; do not choose one merely to make prices comparable.",
        )
        run_backfill = st.form_submit_button("Import saved PO prices", type="primary")

    if run_backfill:
        try:
            selected_metadata = next(
                dataset for dataset in eligible_datasets
                if str(dataset.get("id")) == selected_dataset_id
            )
            if selected_metadata.get("currency"):
                stored_currency = str(selected_metadata["currency"]).upper()
                if stored_currency != selected_currency:
                    raise ValueError(
                        f"This dataset was saved with {stored_currency}. Select that currency to continue."
                    )
            saved_rows = firestore_db.get_dataset_records(
                company_id, selected_dataset_id, collection_name="records"
            )
            ledger = pd.DataFrame(saved_rows)
            observations = price_intelligence.build_purchase_order_price_records(
                ledger,
                selected_currency,
                source_dataset_id=selected_dataset_id,
            )
            imported_count = 0
            for start in range(0, len(observations), 10000):
                imported_count += firestore_db.save_company_price_records(
                    company_id, observations[start:start + 10000]
                )
            st.success(
                f"Backfill complete: {imported_count:,} purchase-order price observations "
                "were imported or safely matched to existing records."
            )
            if not observations:
                st.info(
                    "No eligible price rows were found. The saved normalized dataset must contain "
                    "item/product, exact unit, positive PO unit price and valid PO date."
                )
        except (ValueError, TypeError, PermissionError, FileNotFoundError, RuntimeError) as exc:
            st.error(str(exc))
        except Exception:
            st.error("The saved dataset could not be backfilled. Existing procurement analysis was not changed.")
