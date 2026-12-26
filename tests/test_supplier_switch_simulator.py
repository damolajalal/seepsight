import pandas as pd

from seepsight.supplier_switch_simulator import compare_supplier_switches, format_supplier_switches


def options():
    return pd.DataFrame([
        {"product_id":"P1","supplier_id":"S1","current_supplier_id":"S1","unit_price":100,"currency":"NGN","unit":"pcs","quantity":10,"lead_time_days":5},
        {"product_id":"P1","supplier_id":"S2","current_supplier_id":"S1","unit_price":90,"currency":"NGN","unit":"pcs","quantity":10,"lead_time_days":7},
    ])


def test_compares_alternative_to_explicit_incumbent():
    result = compare_supplier_switches(options())
    row = result["table"].iloc[0]
    assert row["unit_price_difference"] == -10
    assert row["estimated_total_difference"] == -100
    assert result["metrics"]["alternatives_compared"] == 1


def test_currency_mismatch_withholds_price_comparison():
    frame = options()
    frame.loc[1, "currency"] = "USD"
    result = compare_supplier_switches(frame)
    assert pd.isna(result["table"].iloc[0]["unit_price_difference"])
    assert result["metrics"]["incompatible_options"] == 1


def test_unit_mismatch_withholds_price_comparison():
    frame = options()
    frame.loc[1, "unit"] = "carton"
    result = compare_supplier_switches(frame)
    assert pd.isna(result["table"].iloc[0]["unit_price_difference"])


def test_missing_or_ambiguous_incumbent_is_not_inferred():
    frame = options().iloc[[1]].copy()
    result = compare_supplier_switches(frame)
    assert result["table"].empty
    assert result["metrics"]["missing_incumbents"] == 1


def test_duplicate_alternative_is_not_double_counted():
    frame = pd.concat([options(), options().iloc[[1]]], ignore_index=True)
    result = compare_supplier_switches(frame)
    assert len(result["table"]) == 1
    assert result["metrics"]["incompatible_options"] == 1


def test_invalid_negative_price_is_excluded():
    frame = options()
    frame.loc[1, "unit_price"] = -2
    result = compare_supplier_switches(frame)
    assert result["metrics"]["invalid_rows"] == 1
    assert result["table"].empty


def test_summary_does_not_claim_switching_benefit():
    assert "does not establish that switching is beneficial" in format_supplier_switches(compare_supplier_switches(options()))
