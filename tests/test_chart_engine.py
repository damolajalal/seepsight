"""Regression tests for shared procurement chart selection."""

import unittest

import pandas as pd

from seepsight import chart_engine


class ChartSelectionTests(unittest.TestCase):
    def test_monthly_spend_question_selects_line(self):
        frame = pd.DataFrame({
            "po_month": ["2026-01", "2026-02"],
            "spend": [1000, 1500],
        })
        self.assertEqual(chart_engine.select_chart(frame, "How has spend changed over time?"), "line")
        self.assertIsNotNone(chart_engine.build_chart(frame, "How has spend changed over time?"))

    def test_supplier_exposure_uses_exposure_not_spend(self):
        frame = pd.DataFrame({
            "supplier": ["A", "B"],
            "total": [100, 250],
        })
        self.assertEqual(chart_engine.select_chart(frame, "Which supplier has the highest exposure?"), "bar")
        self.assertIsNotNone(chart_engine.build_chart(frame, "Which supplier has the highest exposure?"))

    def test_market_benchmark_requires_both_actual_and_benchmark(self):
        incomplete = pd.DataFrame({
            "market_price_date": ["2026-01-01"],
            "market_price": [100],
        })
        self.assertIsNone(chart_engine.build_chart(incomplete, "Compare actual price with market benchmark over time"))

    def test_no_chart_is_returned_for_unavailable_relationship_fields(self):
        frame = pd.DataFrame({"supplier": ["A"], "total": [10]})
        self.assertIsNone(chart_engine.build_chart(frame, "Show supplier to commodity to issue flow"))


if __name__ == "__main__":
    unittest.main()
