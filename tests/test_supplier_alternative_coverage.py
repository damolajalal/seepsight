import unittest
import pandas as pd

from seepsight.supplier_alternative_coverage import (
    analyse_supplier_alternative_coverage,
    format_supplier_alternative_coverage,
)


class SupplierAlternativeCoverageTests(unittest.TestCase):
    def test_exact_product_id_alternatives_combine_po_and_quote_evidence(self):
        orders = pd.DataFrame([
            {"po_id": "PO1", "supplier_id": "S1", "supplier": "Primary", "product_id": "P1", "po_date": "2026-01-02"},
            {"po_id": "PO2", "supplier_id": "S2", "supplier": "Alt PO", "product_id": "P1", "po_date": "2026-02-02"},
        ])
        quotes = pd.DataFrame([
            {"quote_id": "Q1", "supplier_id": "S2", "supplier": "Alt PO", "product_id": "P1", "quote_date": "2026-03-01"},
            {"quote_id": "Q2", "supplier_id": "S3", "supplier": "Quote only", "product_id": "P1", "quote_date": "2026-03-02"},
        ])
        products = pd.DataFrame([{"product_id": "P1", "product": "Widget", "preferred_supplier_id": "S1"}])
        result = analyse_supplier_alternative_coverage(orders, quotes, products)
        product = result["products"][0]
        assert product["alternative_count"] == 2
        alt_po = next(row for row in product["alternatives"] if row["supplier_id"] == "S2")
        assert alt_po["evidence"] == "Historical purchases and quotations"
        assert alt_po["purchase_order_ids"] == ["PO2"]
        assert alt_po["quote_ids"] == ["Q1"]
        quote_only = next(row for row in product["alternatives"] if row["supplier_id"] == "S3")
        assert quote_only["evidence"] == "Quotation records only"
        assert "not confirmed qualified" in format_supplier_alternative_coverage(result)


    def test_never_matches_different_product_ids_or_similar_descriptions(self):
        orders = pd.DataFrame([
            {"po_id": "PO1", "supplier_id": "S1", "product_id": "P1", "product": "Steel rod"},
            {"po_id": "PO2", "supplier_id": "S2", "product_id": "P2", "product": "Steel rods"},
        ])
        products = pd.DataFrame([{"product_id": "P1", "product": "Steel rod", "preferred_supplier_id": "S1"}])
        result = analyse_supplier_alternative_coverage(orders, products=products)
        assert result["products"][0]["alternative_count"] == 0


    def test_supplier_status_is_not_assumed_when_missing(self):
        orders = pd.DataFrame([
            {"po_id": "PO1", "supplier_id": "S1", "product_id": "P1"},
            {"po_id": "PO2", "supplier_id": "S2", "product_id": "P1"},
        ])
        products = pd.DataFrame([{"product_id": "P1", "preferred_supplier_id": "S1"}])
        result = analyse_supplier_alternative_coverage(orders, products=products)
        alt = result["products"][0]["alternatives"][0]
        assert alt["supplier_id"] == "S2"
        assert alt["recorded_supplier_status"] is None


    def test_duplicate_and_withdrawn_quote_rows_are_excluded(self):
        quotes = pd.DataFrame([
            {"quote_id": "Q1", "supplier_id": "S1", "product_id": "P1", "quote_status": "withdrawn"},
            {"quote_id": "Q2", "supplier_id": "S2", "product_id": "P1"},
            {"quote_id": "Q2", "supplier_id": "S2", "product_id": "P1"},
        ])
        result = analyse_supplier_alternative_coverage(quotations=quotes)
        assert result["excluded_rows"]["quotations"] == 2
        assert result["status"] == "success"
        product = result["products"][0]
        assert product["observed_supplier_count"] == 1
        assert product["alternative_count"] is None
        assert product["alternatives"] == []


    def test_no_alternatives_is_not_presented_as_no_risk(self):
        products = pd.DataFrame([{"product_id": "P1", "preferred_supplier_id": "S1"}])
        result = analyse_supplier_alternative_coverage(products=products)
        assert result["products"][0]["coverage_status"] == "No alternative supplier evidence found"

    def test_without_preferred_supplier_does_not_label_observed_sources_as_alternatives(self):
        orders = pd.DataFrame([
            {"po_id": "PO1", "supplier_id": "S1", "product_id": "P1"},
            {"po_id": "PO2", "supplier_id": "S2", "product_id": "P1"},
        ])
        result = analyse_supplier_alternative_coverage(orders)
        product = result["products"][0]
        assert product["preferred_supplier_id"] is None
        assert product["alternative_count"] is None
        assert product["alternatives"] == []
        assert product["observed_supplier_count"] == 2
