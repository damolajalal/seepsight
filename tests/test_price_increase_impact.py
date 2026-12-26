import pandas as pd

from seepsight.price_increase_impact import analyse_price_increase_impact, format_price_increase_impact


def data():
    return pd.DataFrame([
        {"product_id":"P1","supplier_id":"S1","quantity":10,"current_unit_price":100,"proposed_unit_price":120,"currency":"NGN","unit":"pcs","effective_date":"2027-01-01"},
        {"product_id":"P2","supplier_id":"S2","quantity":5,"current_unit_price":20,"proposed_unit_price":18,"currency":"NGN","unit":"kg"},
    ])


def test_calculates_per_item_and_aggregate_impact():
    result = analyse_price_increase_impact(data())
    row = result["table"].iloc[0]
    assert row["estimated_total_increase"] == 200
    assert row["increase_percent"] == 20
    assert result["metrics"]["total_estimated_increase"]["NGN"] == 190


def test_price_reduction_is_negative_impact_not_savings_claim():
    result = analyse_price_increase_impact(data().iloc[[1]])
    assert result["table"].iloc[0]["estimated_total_increase"] == -10
    assert "not confirmed" in format_price_increase_impact(result)


def test_invalid_or_missing_values_are_excluded():
    frame = data()
    frame.loc[0, "quantity"] = -1
    result = analyse_price_increase_impact(frame)
    assert result["metrics"]["invalid_rows"] == 1
    assert len(result["table"]) == 1


def test_currency_totals_are_never_combined():
    frame = data()
    frame.loc[1, "currency"] = "USD"
    result = analyse_price_increase_impact(frame)
    assert result["metrics"]["total_estimated_increase"] == {"NGN": 200.0, "USD": -10.0}
    assert "separated by currency" in result["summary"]


def test_missing_schema_is_explicitly_inconclusive():
    result = analyse_price_increase_impact(pd.DataFrame([{"product_id":"P1"}]))
    assert "current_unit_price" in result["summary"]
    assert result["table"].empty


def test_no_invented_quantity_or_price():
    frame = data().drop(columns=["quantity"])
    result = analyse_price_increase_impact(frame)
    assert result["table"].empty
    assert "quantity" in result["summary"]
