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

    def test_grouped_time_trend_renders_a_separate_line_per_supplier(self):
        frame = pd.DataFrame({
            "po_month": ["2026-01", "2026-02", "2026-01", "2026-02"],
            "supplier": ["A", "A", "B", "B"],
            "spend": [100, 150, 200, 175],
        })
        figure = chart_engine.build_chart(frame, "supplier spend trend over time")
        self.assertIsNotNone(figure)
        self.assertEqual(len(figure.data), 2)
        self.assertEqual({trace.name for trace in figure.data}, {"A", "B"})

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

    def test_all_supported_chart_families_render_when_fields_exist(self):
        cases = [
            ("line", pd.DataFrame({"po_month": ["2026-01", "2026-02"], "spend": [100, 200]}), "spend trend over time"),
            ("area", pd.DataFrame({"po_month": ["2026-01", "2026-02"], "spend": [100, 200]}), "cumulative spend trend over time"),
            ("stacked", pd.DataFrame({"po_month": ["2026-01", "2026-02"], "finding_type": ["Late", "Short"], "spend": [100, 200]}), "issue composition over time"),
            ("donut", pd.DataFrame({"supplier": ["A", "B"], "exposure": [100, 200]}), "supplier exposure share"),
            ("scatter", pd.DataFrame({"x": [1, 2], "y": [3, 5]}), "correlation relationship"),
            ("bubble", pd.DataFrame({"supplier": ["A", "B"], "spend": [1000, 2000], "exposure": [100, 300]}), "supplier risk spend exposure"),
            ("heatmap", pd.DataFrame({"supplier": ["A", "A", "B", "B"], "finding_type": ["Late", "Short", "Late", "Short"], "exposure": [10, 20, 30, 40]}), "supplier issue matrix"),
            ("dual_line", pd.DataFrame({"po_month": ["2026-01", "2026-02"], "avg_po_unit_price": [10, 12], "market_price": [9, 11]}), "actual versus market benchmark over time"),
            ("dumbbell", pd.DataFrame({"supplier": ["A", "B"], "avg_po_unit_price": [10, 12], "market_price": [9, 11]}), "benchmark comparison by supplier"),
            ("waterfall", pd.DataFrame({"finding_type": ["Late", "Overprice"], "exposure": [10, 20]}), "exposure components waterfall"),
            ("box", pd.DataFrame({"avg_po_unit_price": [10, 12, 13, 50]}), "price distribution and outliers"),
            ("sankey", pd.DataFrame({"supplier": ["A", "B"], "product": ["Rice", "Oil"], "finding_type": ["Late", "Short"], "exposure": [10, 20]}), "supplier to commodity to issue flow"),
        ]
        for expected, frame, question in cases:
            with self.subTest(chart=expected):
                self.assertEqual(chart_engine.select_chart(frame, question), expected)
                self.assertIsNotNone(chart_engine.build_chart(frame, question))

    def test_no_chart_is_returned_for_unavailable_relationship_fields(self):
        frame = pd.DataFrame({"supplier": ["A"], "total": [10]})
        self.assertIsNone(chart_engine.build_chart(frame, "Show supplier to commodity to issue flow"))


    def test_time_series_choices_keep_line_and_table_not_bar(self):
        frame = pd.DataFrame({"po_month": ["2026-02", "2026-01"], "spend": [200, 100]})
        self.assertEqual(chart_engine.available_chart_types(frame, "spend trend over time"), ["Recommended", "Line", "Table"])
        figure = chart_engine.build_chart(frame, "spend trend over time", chart_type="line")
        self.assertEqual(list(figure.data[0].x), ["2026-01", "2026-02"])

    def test_non_temporal_supplier_comparison_offers_supported_chart_views(self):
        frame = pd.DataFrame({"supplier": ["A", "B"], "exposure": [100, 250]})
        self.assertEqual(chart_engine.available_chart_types(frame, "supplier exposure"), ["Recommended", "Bar", "Donut", "Table"])
        self.assertIsNotNone(chart_engine.build_chart(frame, "supplier exposure", chart_type="bar"))
        self.assertIsNotNone(chart_engine.build_chart(frame, "supplier exposure", chart_type="donut"))

    def test_chart_type_override_rejects_unsupported_data(self):
        frame = pd.DataFrame({"supplier": ["A"], "exposure": [100]})
        self.assertIsNone(chart_engine.build_chart(frame, "supplier exposure", chart_type="line"))

    def test_temporal_chart_options_do_not_offer_categorical_bar(self):
        frame = pd.DataFrame({"po_month": ["2026-01", "2026-02"], "supplier": ["A", "A"], "spend": [100, 200]})
        choices = chart_engine.available_chart_types(frame, "supplier spend trend over time")
        self.assertIn("Line", choices)
        self.assertNotIn("Bar", choices)


if __name__ == "__main__":
    unittest.main()
