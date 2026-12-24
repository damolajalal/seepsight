"""Regression tests for dataset-recognition confidence bounds."""

import unittest
import pandas as pd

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


if __name__ == "__main__":
    unittest.main()
