"""Regression tests for dataset-recognition confidence bounds."""

import unittest
import pandas as pd

from seepsight import engine
from seepsight.engine import DATASET_REGISTRY, detect_dataset_type


class DatasetRecognitionConfidenceTests(unittest.TestCase):
    def test_all_dataset_signals_are_bounded_between_zero_and_one(self):
        columns = sorted({signal for spec in DATASET_REGISTRY.values() for signal in spec["signals"]})
        frame = pd.DataFrame(columns=columns)
        ranked = detect_dataset_type(frame, "procurement supplier invoice orders approvals.csv")
        self.assertTrue(ranked)
        for candidate in ranked:
            self.assertGreaterEqual(candidate["confidence"], 0.0)
            self.assertLessEqual(candidate["confidence"], 1.0)

    def test_column_mapping_candidate_scores_are_bounded_after_priority_adjustments(self):
        frame = pd.DataFrame([{
            "PO Number": "PO-001",
            "Supplier Name": "Example Supplier",
            "Quantity": 10,
            "Unit Price": 25,
            "PO Date": "2026-01-01",
        }])
        candidates = engine.mapping_candidates(
            frame, fields=["ordered_qty", "po_unit_price"]
        )
        for options in candidates.values():
            for candidate in options:
                self.assertGreaterEqual(candidate["confidence"], 0.0)
                self.assertLessEqual(candidate["confidence"], 1.0)

    def test_user_confirmed_mapping_confidence_is_exactly_one(self):
        frame = pd.DataFrame([{"PO Number": "PO-001"}])
        mapping = engine._map_table(
            frame, ["po_id"], engine.DEFAULT_CONFIG,
            overrides={"po_id": "PO Number"},
        )
        self.assertEqual(mapping["po_id"]["confidence"], 1.0)


if __name__ == "__main__":
    unittest.main()
