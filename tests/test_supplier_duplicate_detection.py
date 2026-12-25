import unittest
import pandas as pd

from seepsight.supplier_duplicate_detection import (
    detect_duplicate_suppliers,
    format_duplicate_supplier_report,
)


class SupplierDuplicateDetectionTests(unittest.TestCase):
    def test_shared_tax_identifier_is_strong_review_candidate_without_exposing_value(self):
        suppliers = pd.DataFrame([
            {"supplier_id": "S1", "supplier": "Acme Ltd", "supplier_tax_id": "TIN-123", "supplier_country": "Nigeria"},
            {"supplier_id": "S2", "supplier": "Acme Trading", "supplier_tax_id": "tin 123", "supplier_country": "Nigeria"},
        ])
        result = detect_duplicate_suppliers(suppliers)
        assert result["candidate_count"] == 1
        candidate = result["candidates"][0]
        assert candidate["match_confidence"] == "strong_identifier_match"
        assert "Tax identifier" in candidate["match_evidence"]
        assert candidate["automatic_merge_performed"] is False
        report = format_duplicate_supplier_report(result)
        assert "TIN-123" not in report


    def test_similar_names_only_are_low_confidence_review_not_duplicate_verdict(self):
        suppliers = pd.DataFrame([
            {"supplier_id": "S1", "supplier": "Acme Industrial Limited", "supplier_country": "Nigeria"},
            {"supplier_id": "S2", "supplier": "Acme Industrial Ltd", "supplier_country": "Nigeria"},
        ])
        result = detect_duplicate_suppliers(suppliers)
        assert result["candidate_count"] == 1
        assert result["candidates"][0]["match_confidence"] == "name_similarity_review"


    def test_distinct_identifiers_do_not_match_even_if_names_are_similar(self):
        suppliers = pd.DataFrame([
            {"supplier_id": "S1", "supplier": "Acme Ltd", "supplier_tax_id": "TIN111", "supplier_country": "Nigeria"},
            {"supplier_id": "S2", "supplier": "Acme Ltd", "supplier_tax_id": "TIN222", "supplier_country": "Nigeria"},
        ])
        result = detect_duplicate_suppliers(suppliers)
        assert result["candidate_count"] == 0


    def test_same_supplier_id_with_conflicting_names_is_data_quality_issue(self):
        suppliers = pd.DataFrame([
            {"supplier_id": "S1", "supplier": "Acme Ltd"},
            {"supplier_id": "s1", "supplier": "Other Ltd"},
        ])
        result = detect_duplicate_suppliers(suppliers)
        assert len(result["duplicate_supplier_id_conflicts"]) == 1


    def test_missing_identifiers_are_not_assumed_distinct_or_duplicate(self):
        suppliers = pd.DataFrame([
            {"supplier_id": "S1", "supplier": "Alpha"},
            {"supplier_id": "S2", "supplier": "Beta"},
        ])
        result = detect_duplicate_suppliers(suppliers)
        assert result["candidate_count"] == 0
        assert "Missing identifiers" in " ".join(result["limitations"])


    def test_incomplete_schema_is_explicit(self):
        result = detect_duplicate_suppliers(pd.DataFrame([{"supplier": "Alpha"}]))
        assert result["status"] == "insufficient_data"
        assert "supplier_id" in result["reason"]



    def test_shared_phone_is_review_signal_not_strong_identity_match(self):
        suppliers = pd.DataFrame([
            {"supplier_id": "S1", "supplier": "Alpha Services", "supplier_phone": "+234 800 000 0000"},
            {"supplier_id": "S2", "supplier": "Beta Services", "supplier_phone": "+2348000000000"},
        ])
        result = detect_duplicate_suppliers(suppliers)
        assert result["candidate_count"] == 1
        assert result["candidates"][0]["match_confidence"] == "shared_business_detail_review"
        assert result["strong_identifier_matches"] == 0
        assert result["shared_detail_reviews"] == 1
