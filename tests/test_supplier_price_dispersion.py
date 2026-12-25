import unittest
from seepsight.supplier_price_dispersion import (
    analyse_supplier_price_dispersion,
    format_supplier_price_dispersion,
)


def records():
    return [
        {"price_record_id": "A1", "source_reference": "PO-A1", "item": "Steel", "unit": "tonne",
         "currency": "NGN", "supplier_id": "S-A", "supplier": "Supplier A", "price": 100,
         "observed_on": "2026-01-01", "source_type": "purchase_order"},
        {"price_record_id": "A2", "source_reference": "PO-A2", "item": "Steel", "unit": "tonne",
         "currency": "NGN", "supplier_id": "S-A", "supplier": "Supplier A", "price": 110,
         "observed_on": "2026-02-01", "source_type": "purchase_order"},
        {"price_record_id": "B1", "source_reference": "PO-B1", "item": "Steel", "unit": "tonne",
         "currency": "NGN", "supplier_id": "S-B", "supplier": "Supplier B", "price": 150,
         "observed_on": "2026-01-10", "source_type": "purchase_order"},
        {"price_record_id": "B2", "source_reference": "PO-B2", "item": "Steel", "unit": "tonne",
         "currency": "NGN", "supplier_id": "S-B", "supplier": "Supplier B", "price": 160,
         "observed_on": "2026-02-10", "source_type": "purchase_order"},
    ]


class SupplierPriceDispersionTests(unittest.TestCase):
    def test_detects_dispersion_only_with_same_item_unit_currency_and_source(self):
        result = analyse_supplier_price_dispersion(records())
        assert result["status"] == "success"
        assert result["comparison_count"] == 1
        group = result["comparisons"][0]
        assert group["status"] == "high_dispersion"
        assert group["spread_percent"] == "38.46"
        assert [row["supplier"] for row in group["suppliers"]] == ["Supplier A", "Supplier B"]
        rendered = format_supplier_price_dispersion(result)
        assert "PO-A1" in rendered and "PO-B2" in rendered
        assert "not external current-market benchmarks" in rendered


    def test_does_not_mix_currency_unit_or_source_type(self):
        rows = records() + [
            {"price_record_id": "B3", "item": "Steel", "unit": "kg", "currency": "NGN",
             "supplier_id": "S-B", "supplier": "Supplier B", "price": 200,
             "observed_on": "2026-03-01", "source_type": "purchase_order"},
            {"price_record_id": "A3", "item": "Steel", "unit": "tonne", "currency": "USD",
             "supplier_id": "S-A", "supplier": "Supplier A", "price": 90,
             "observed_on": "2026-03-01", "source_type": "purchase_order"},
            {"price_record_id": "A4", "item": "Steel", "unit": "tonne", "currency": "NGN",
             "supplier_id": "S-A", "supplier": "Supplier A", "price": 99,
             "observed_on": "2026-03-01", "source_type": "market_reference"},
        ]
        result = analyse_supplier_price_dispersion(rows)
        assert result["comparison_count"] == 1
        assert result["comparisons"][0]["currency"] == "NGN"
        assert result["comparisons"][0]["unit"] == "tonne"
        assert result["comparisons"][0]["source_type"] == "purchase_order"


    def test_requires_multiple_observations_per_supplier_and_multiple_suppliers(self):
        result = analyse_supplier_price_dispersion(records()[:3])
        assert result["status"] == "insufficient_data"
        assert result["comparisons"] == []
        assert result["insufficient_groups"][0]["supplier_count_with_sufficient_history"] == 1


    def test_missing_supplier_identity_and_invalid_prices_are_excluded(self):
        rows = records() + [
            {"item": "Steel", "unit": "tonne", "currency": "NGN", "price": 999,
             "observed_on": "2026-03-01", "source_type": "purchase_order"},
            {"item": "Steel", "unit": "tonne", "currency": "NGN", "supplier": "Supplier C",
             "price": float("inf"), "observed_on": "2026-03-01", "source_type": "purchase_order"},
        ]
        result = analyse_supplier_price_dispersion(rows)
        assert result["comparison_count"] == 1
        assert result["comparisons"][0]["supplier_count"] == 2


    def test_rejects_invalid_configuration(self):
        import pytest
        with pytest.raises(ValueError):
            analyse_supplier_price_dispersion(records(), threshold=1)
        with pytest.raises(ValueError):
            analyse_supplier_price_dispersion(records(), minimum_observations=1)
