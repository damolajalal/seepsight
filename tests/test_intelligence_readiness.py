import pandas as pd

from seepsight.intelligence_readiness import assess_intelligence_readiness, format_intelligence_readiness


def test_scores_source_presence_identifier_and_supporting_fields():
    result = assess_intelligence_readiness({
        "purchase_orders": pd.DataFrame([{
            "po_id":"PO1","supplier_id":"S1","po_date":"2026-01-01",
            "quantity":5,"unit_price":12,
        }])
    })
    row = result["table"].iloc[0]
    assert row["readiness_points"] == 100
    assert result["metrics"]["areas_available"] == 1
    assert result["metrics"]["areas_not_assessed"] == 6


def test_missing_source_areas_are_not_zero_scored_failures():
    result = assess_intelligence_readiness({})
    assert result["metrics"]["readiness_score"] is None
    assert result["metrics"]["areas_not_assessed"] == 7
    assert set(result["table"]["status"]) == {"Not assessed"}


def test_missing_identifier_reduces_readiness():
    result = assess_intelligence_readiness({
        "purchase_orders": pd.DataFrame([{"supplier_id":"S1","quantity":5}])
    })
    row = result["table"].iloc[0]
    assert row["identifier_present"] is False
    assert row["readiness_points"] < 100


def test_blank_identifiers_reduce_completeness():
    result = assess_intelligence_readiness({
        "purchase_orders": pd.DataFrame([
            {"po_id":"PO1","supplier_id":"S1","po_date":"2026-01-01","quantity":5,"unit_price":12},
            {"po_id":"","supplier_id":"S2","po_date":"2026-01-02","quantity":3,"unit_price":10},
        ])
    })
    row = result["table"].iloc[0]
    assert row["identifier_completeness_percent"] == 50
    assert row["readiness_points"] < 100


def test_empty_tables_and_non_dataframes_are_not_evidence():
    result = assess_intelligence_readiness({
        "purchase_orders": pd.DataFrame(),
        "suppliers": [{"supplier_id":"S1"}],
    })
    assert result["metrics"]["areas_available"] == 0


def test_score_is_not_described_as_a_maturity_or_audit_rating():
    result = assess_intelligence_readiness({
        "purchase_orders": pd.DataFrame([{"po_id":"PO1"}])
    })
    assert "not a procurement maturity rating" in result["summary"]
    assert "Does not test accuracy" in result["table"].iloc[0]["limitations"]


def test_duplicate_identifiers_reduce_readiness_and_are_reported():
    result = assess_intelligence_readiness({
        "purchase_orders": pd.DataFrame([
            {"po_id": "PO1", "supplier_id": "S1", "po_date": "2026-01-01",
             "quantity": 5, "unit_price": 12},
            {"po_id": "PO1", "supplier_id": "S2", "po_date": "2026-01-02",
             "quantity": 3, "unit_price": 10},
        ])
    })
    row = result["table"].iloc[0]
    assert row["identifier_completeness_percent"] == 100
    assert row["identifier_uniqueness_percent"] == 50
    assert row["duplicate_identifier_count"] == 1
    assert row["readiness_points"] == 92.5


def test_missing_identifier_is_reported_as_zero_completeness_and_uniqueness():
    result = assess_intelligence_readiness({
        "purchase_orders": pd.DataFrame([
            {"supplier_id": "S1", "po_date": "2026-01-01",
             "quantity": 5, "unit_price": 12},
            {"supplier_id": "S2", "po_date": "2026-01-02",
             "quantity": 3, "unit_price": 10},
        ])
    })
    row = result["table"].iloc[0]
    assert row["identifier_completeness_percent"] == 0
    assert row["identifier_uniqueness_percent"] == 0
    assert row["duplicate_identifier_count"] == 0


def test_readiness_formatter_shows_area_scores_duplicates_and_unassessed_areas():
    result = assess_intelligence_readiness({
        "purchase_orders": pd.DataFrame([
            {"po_id": "PO1", "supplier_id": "S1", "po_date": "2026-01-01",
             "quantity": 5, "unit_price": 12},
            {"po_id": "PO1", "supplier_id": "S2", "po_date": "2026-01-02",
             "quantity": 3, "unit_price": 10},
        ])
    })
    rendered = format_intelligence_readiness(result)
    assert "Purchase orders: 92.5/100" in rendered
    assert "Duplicate identifiers detected: 1" in rendered
    assert "Suppliers: Not assessed" in rendered
    assert "does not prove cross-table joins" in rendered
