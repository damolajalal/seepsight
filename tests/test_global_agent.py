"""Tests for the persistent page-aware agent entry point."""
import unittest

import pandas as pd

from seepsight.global_agent import _is_page_summary, _page_frames, _page_summary


class GlobalAgentTests(unittest.TestCase):
    def test_page_context_selects_only_relevant_workspace_tables(self):
        workspace = {
            "findings": pd.DataFrame([{"finding_type": "Defective goods"}]),
            "evidence": pd.DataFrame([{"po_id": "PO-1"}]),
            "supplier_month": pd.DataFrame([{"supplier": "A"}]),
        }
        frames = _page_frames(workspace, "Findings")
        self.assertEqual(set(frames), {"findings", "evidence"})

    def test_page_summary_reports_real_table_rows_and_fields(self):
        workspace = {
            "monthly": pd.DataFrame([{"po_month": "2026-01", "spend": 100}]),
            "findings": pd.DataFrame([
                {"finding_type": "Defective goods", "severity": "High"},
                {"finding_type": "Missing delivery date", "severity": "Medium"},
            ]),
        }
        result = _page_summary(workspace, "Overview")
        self.assertIn("Overview", result["answer"])
        table = result["table"]
        self.assertEqual(set(table["Data area"]), {"Monthly", "Findings"})
        self.assertEqual(int(table.loc[table["Data area"] == "Findings", "Records available"].iloc[0]), 2)

    def test_page_summary_intent_is_detected_without_matching_unrelated_questions(self):
        self.assertTrue(_is_page_summary("Can you explain this page?"))
        self.assertTrue(_is_page_summary("Summarize this"))
        self.assertFalse(_is_page_summary("Which supplier has the highest exposure?"))


if __name__ == "__main__":
    unittest.main()
