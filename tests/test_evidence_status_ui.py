"""Regression tests for consistent evidence-status wording and mobile tables."""

import re
import unittest
from pathlib import Path

from seepsight import ui


class EvidenceStatusUITests(unittest.TestCase):
    def test_unavailable_is_distinct_from_missing_source_data(self):
        self.assertEqual(
            ui.evidence_status_message("unavailable", "Delivery records"),
            "This workspace has no available Delivery records.",
        )

    def test_not_recorded_explains_source_data_gap(self):
        self.assertEqual(
            ui.evidence_status_message("not_recorded", "Receipt date"),
            "The supplied source data does not record Receipt date.",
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


    def test_page_evidence_status_helpers_are_evaluated_not_rendered_as_literals(self):
        for page in ("overview.py", "findings.py", "suppliers.py", "analysis.py"):
            source = (Path(__file__).resolve().parents[1] / "pages" / page).read_text(encoding="utf-8")
            helper_lines = [
                line for line in source.splitlines()
                if "ui.evidence_status_message(" in line
            ]
            self.assertTrue(helper_lines, page)
            for line in helper_lines:
                self.assertRegex(line, r'\bst\.(?:caption|info|warning)\((?:f["\']|ui\.evidence_status_message\()', line)

    def test_findings_page_has_clear_section_hierarchy(self):
        source = (Path(__file__).resolve().parents[1] / "pages" / "findings.py").read_text(encoding="utf-8")
        labels = (
            "Signal overview",
            "Financial context",
            "Supplier performance",
            "Detector coverage and next actions",
        )
        positions = [source.index(label) for label in labels]
        self.assertEqual(positions, sorted(positions))


if __name__ == "__main__":
    unittest.main()
