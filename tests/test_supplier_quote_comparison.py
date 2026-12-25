import unittest
import pandas as pd

from seepsight.supplier_quote_comparison import (
    compare_supplier_quotes,
    format_supplier_quote_comparison,
)


def quote(quote_id, supplier_id, price, **extra):
    row = {
        "quote_id": quote_id, "requisition_id": "REQ-1",
        "product_id": "P-1", "product": "Steel",
        "supplier_id": supplier_id, "supplier": supplier_id,
        "quote_date": "2026-10-01", "quote_unit_price": price,
        "currency": "NGN", "unit_of_measure": "tonne",
    }
    row.update(extra)
    return row


class SupplierQuoteComparisonTests(unittest.TestCase):
    def test_compares_only_exact_requisition_product_unit_currency_and_specification(self):
        rows = [
            quote("Q1", "S1", 100, specification="Grade A"),
            quote("Q2", "S2", 125, specification="Grade A"),
            quote("Q3", "S3", 50, specification="Grade B"),
            quote("Q4", "S4", 80, currency="USD", specification="Grade A"),
            quote("Q5", "S5", 90, unit_of_measure="kg", specification="Grade A"),
            quote("Q6", "S6", 95, requisition_id="REQ-2", specification="Grade A"),
        ]
        result = compare_supplier_quotes(pd.DataFrame(rows))
        assert result["status"] == "success"
        assert result["comparison_count"] == 1
        group = result["comparisons"][0]
        assert group["supplier_count"] == 2
        assert group["lowest_quote"] == "100"
        assert group["highest_quote"] == "125"
        assert group["preferred_price_candidate"] == "S1"
        rendered = format_supplier_quote_comparison(result)
        assert "not automatically the best-value" in rendered


    def test_requires_supplier_identity_and_complete_comparison_fields(self):
        rows = [
            quote("Q1", "S1", 100),
            quote("Q2", "", 110),
        ]
        result = compare_supplier_quotes(pd.DataFrame(rows))
        assert result["status"] == "insufficient_data"
        assert result["excluded_rows"] == 1


    def test_duplicate_supplier_quotes_make_group_ambiguous(self):
        rows = [quote("Q1", "S1", 100), quote("Q2", "S1", 105), quote("Q3", "S2", 110)]
        result = compare_supplier_quotes(pd.DataFrame(rows))
        assert result["status"] == "insufficient_data"
        assert "ambiguous" in result["insufficient_groups"][0]["reason"]


    def test_expired_quotes_are_excluded_when_as_of_date_is_supplied(self):
        rows = [
            quote("Q1", "S1", 100, quote_valid_until="2026-09-30"),
            quote("Q2", "S2", 110, quote_valid_until="2026-12-31"),
        ]
        result = compare_supplier_quotes(pd.DataFrame(rows), as_of_date="2026-10-01")
        assert result["status"] == "insufficient_data"
        assert result["excluded_rows"] == 1


    def test_missing_schema_is_explicitly_inconclusive(self):
        result = compare_supplier_quotes(pd.DataFrame([{"quote_id": "Q1"}]))
        assert result["status"] == "insufficient_data"
        assert "requisition_id" in result["reason"]
