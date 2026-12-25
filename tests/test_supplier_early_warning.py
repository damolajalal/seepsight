import unittest
import pandas as pd

from seepsight.supplier_early_warning import analyse_supplier_early_warnings


def _rows(months=6):
    rows = []
    for month in range(1, months + 1):
        rows.append({
            "supplier": "Supplier A", "po_month": f"2026-{month:02d}",
            "orders": 10, "late_rate": 0.05 if month <= 3 else 0.30,
        })
    return rows


class SupplierEarlyWarningTests(unittest.TestCase):
    def test_early_warning_detects_observed_deterioration(self):
        result = analyse_supplier_early_warnings(pd.DataFrame(_rows()))
        assert result["status"] == "success"
        row = result["signals"].iloc[0]
        assert row["Direction"] == "Worsened"
        assert row["Change (percentage points)"] == 25.0
        assert row["Recent window"] == "2026-04 to 2026-06"


    def test_requires_six_distinct_months_not_duplicate_rows(self):
        rows = _rows(3)
        rows = rows + rows
        result = analyse_supplier_early_warnings(pd.DataFrame(rows))
        assert result["status"] == "insufficient_data"


    def test_duplicate_months_are_weighted_when_order_counts_are_available(self):
        rows = _rows()
        rows += [{
            "supplier": "Supplier A", "po_month": "2026-01",
            "orders": 30, "late_rate": 0.15,
        }]
        result = analyse_supplier_early_warnings(pd.DataFrame(rows))
        assert result["status"] == "success"
        assert result["signals"].iloc[0]["Months compared"] == 6


    def test_missing_and_out_of_range_rates_are_not_zero(self):
        rows = _rows()
        rows[0]["late_rate"] = 1.5
        rows[1]["late_rate"] = None
        result = analyse_supplier_early_warnings(pd.DataFrame(rows))
        assert result["status"] == "insufficient_data"


    def test_fill_rate_is_inverted_to_report_worsening_unfilled_rate(self):
        rows = []
        for month in range(1, 7):
            rows.append({
                "supplier": "Supplier B", "po_month": f"2026-{month:02d}",
                "orders": 5, "fill_rate": 0.98 if month <= 3 else 0.70,
            })
        result = analyse_supplier_early_warnings(pd.DataFrame(rows))
        assert result["status"] == "success"
        assert result["signals"].iloc[0]["Direction"] == "Worsened"
        assert result["signals"].iloc[0]["Performance measure"] == "Unfilled-quantity rate"


    def test_missing_required_columns_is_inconclusive(self):
        result = analyse_supplier_early_warnings(pd.DataFrame({"orders": [1]}))
        assert result["status"] == "insufficient_data"
        assert result["missing_fields"] == ["po_month", "supplier"]
