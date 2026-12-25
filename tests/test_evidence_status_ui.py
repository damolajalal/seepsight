"""Regression tests for consistent evidence-status wording and mobile tables."""

import unittest

from seepsight import ui


class EvidenceStatusUITests(unittest.TestCase):
    def test_unavailable_is_distinct_from_missing_source_data(self):
        self.assertEqual(
            ui.evidence_status_message("unavailable", "Delivery records"),
            "Delivery records is unavailable in this workspace.",
        )

    def test_not_recorded_explains_source_data_gap(self):
        self.assertEqual(
            ui.evidence_status_message("not_recorded", "Receipt date"),
            "Receipt date was not recorded in the supplied source data.",
        )

    def test_insufficient_evidence_does_not_imply_no_risk(self):
        message = ui.evidence_status_message("insufficient_evidence", "supplier delivery performance")
        self.assertIn("do not provide sufficient evidence", message)
        self.assertIn("supplier delivery performance", message)

    def test_unknown_status_is_rejected(self):
        with self.assertRaises(ValueError):
            ui.evidence_status_message("clear", "Delivery records")

    def test_mobile_tables_allow_horizontal_scrolling(self):
        self.assertIn("overflow-x: auto", ui.CSS)
        self.assertIn("-webkit-overflow-scrolling: touch", ui.CSS)
        self.assertIn("@media (max-width: 768px)", ui.CSS)


if __name__ == "__main__":
    unittest.main()
