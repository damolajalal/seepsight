import pandas as pd

from seepsight.purchase_consolidation import simulate_purchase_consolidation


def orders():
    return pd.DataFrame([
        {"product_id":"P1","scenario":"baseline","order_id":"PO1","quantity":4,"unit_price":10,"currency":"NGN","unit":"pcs"},
        {"product_id":"P1","scenario":"baseline","order_id":"PO2","quantity":6,"unit_price":10,"currency":"NGN","unit":"pcs"},
        {"product_id":"P1","scenario":"consolidated","order_id":"PO3","quantity":10,"unit_price":9,"currency":"NGN","unit":"pcs"},
    ])


def test_compares_explicit_baseline_and_consolidated_scenario():
    result = simulate_purchase_consolidation(orders())
    row = result["table"].iloc[0]
    assert row["baseline_order_count"] == 2
    assert row["consolidated_order_count"] == 1
    assert row["estimated_difference"] == -10


def test_missing_scenario_is_not_assumed():
    result = simulate_purchase_consolidation(orders().iloc[:2])
    assert result["table"].empty
    assert result["metrics"]["incomparable_products"] == 1


def test_mixed_currency_or_units_are_withheld():
    frame = orders()
    frame.loc[2, "currency"] = "USD"
    result = simulate_purchase_consolidation(frame)
    assert result["table"].empty
    assert result["metrics"]["incomparable_products"] == 1


def test_duplicate_order_ids_are_withheld():
    frame = orders()
    frame.loc[1, "order_id"] = "PO1"
    result = simulate_purchase_consolidation(frame)
    assert result["table"].empty


def test_invalid_values_are_excluded():
    frame = orders()
    frame.loc[0, "quantity"] = -4
    result = simulate_purchase_consolidation(frame)
    assert result["metrics"]["invalid_rows"] == 1
    assert result["table"].empty


def test_no_assumed_discount_or_operational_savings():
    result = simulate_purchase_consolidation(orders())
    assert "not confirmed savings" in result["summary"]
    assert "No volume discount" in result["table"].iloc[0]["limitations"]
