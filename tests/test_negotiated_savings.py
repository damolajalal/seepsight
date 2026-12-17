import pandas as pd

from seepsight.control_detectors import calculate_negotiated_savings


def _matched_row(**overrides):
    row = {
        "contract_id": "C-1",
        "po_id": "PO-1",
        "supplier": "Supplier A",
        "product_id": "ITEM-1",
        "currency": "NGN",
        "unit_of_measure": "kg",
        "baseline_unit_price": 120,
        "contract_unit_price": 100,
        "ordered_qty": 100,
        "po_unit_price": 110,
        "po_date": "2026-02-01",
        "contract_start_date": "2026-01-01",
        "contract_end_date": "2026-12-31",
    }
    row.update(overrides)
    return row


def test_negotiated_savings_are_estimates_and_leakage_uses_actual_po_rate():
    result = calculate_negotiated_savings(pd.DataFrame([_matched_row()]))

    assert len(result) == 1
    assert result.iloc[0]["estimated_negotiated_savings"] == 2000
    assert result.iloc[0]["estimated_savings_leakage"] == 1000
    assert result.iloc[0]["savings_status"] == "committed estimate; settlement not verified"
    assert "not realised cash savings" in result.iloc[0]["evidence"]


def test_negotiated_savings_skips_missing_baseline_and_nonpositive_quantity():
    data = pd.DataFrame([
        _matched_row(baseline_unit_price=None),
        _matched_row(ordered_qty=0),
    ])

    assert calculate_negotiated_savings(data).empty


def test_negotiated_savings_skips_orders_outside_contract_effective_dates():
    data = pd.DataFrame([_matched_row(po_date="2027-01-01")])

    assert calculate_negotiated_savings(data).empty


def test_negotiated_savings_does_not_report_leakage_without_actual_po_price():
    row = _matched_row()
    del row["po_unit_price"]

    result = calculate_negotiated_savings(pd.DataFrame([row]))

    assert len(result) == 1
    assert result.iloc[0]["estimated_negotiated_savings"] == 2000
    assert pd.isna(result.iloc[0]["estimated_savings_leakage"])
    assert "leakage cannot be assessed" in result.iloc[0]["evidence"]


def test_negotiated_savings_requires_complete_matching_context():
    data = pd.DataFrame([_matched_row(currency=""), _matched_row(unit_of_measure=None)])

    assert calculate_negotiated_savings(data).empty
