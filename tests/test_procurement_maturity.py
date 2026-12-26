import pandas as pd

from seepsight.procurement_maturity import assess_procurement_maturity


def test_assesses_populated_procurement_dimensions():
    result = assess_procurement_maturity({
        "purchase_orders": pd.DataFrame([{
            "po_id":"PO1","po_date":"2026-01-01","supplier_id":"S1",
            "quantity":4,"unit_price":10,
        }]),
        "suppliers": pd.DataFrame([{"supplier_id":"S1","supplier_name":"Vendor"}]),
    })
    assert result["metrics"]["dimensions_assessed"] == 2
    assert result["metrics"]["overall_coverage_percent"] is not None
    assert "not an industry benchmark" in result["summary"]


def test_missing_tables_are_not_assessed_not_failed():
    result = assess_procurement_maturity({})
    assert result["metrics"]["dimensions_assessed"] == 0
    assert result["metrics"]["dimensions_not_assessed"] == 7
    assert set(result["table"]["evidence_status"]) == {"Not assessed"}


def test_partial_fields_are_reported():
    result = assess_procurement_maturity({
        "invoices": pd.DataFrame([{"invoice_id":"I1","amount":20}])
    })
    row = result["table"].loc[result["table"]["dimension"] == "Invoice and payment controls"].iloc[0]
    assert row["evidence_status"] == "Limited data coverage"
    assert "supplier_id" in row["missing_fields"]


def test_empty_tables_do_not_count_as_evidence():
    result = assess_procurement_maturity({"purchase_orders": pd.DataFrame()})
    row = result["table"].iloc[0]
    assert row["evidence_status"] == "Not assessed"
    assert pd.isna(row["field_coverage_percent"])


def test_non_dataframe_values_are_ignored():
    result = assess_procurement_maturity({"purchase_orders": [{"po_id":"PO1"}]})
    assert result["metrics"]["dimensions_assessed"] == 0


def test_full_field_coverage_does_not_claim_controls_work():
    result = assess_procurement_maturity({
        "purchase_orders": pd.DataFrame([{
            "po_id":"PO1","po_date":"2026-01-01","supplier_id":"S1",
            "quantity":4,"unit_price":10,
        }])
    })
    row = result["table"].iloc[0]
    assert row["evidence_status"] == "Strong data coverage"
    assert "does not verify control design" in row["interpretation"]
