"""Regression tests for restoring saved analysis and price-history tables."""

import unittest
from unittest.mock import patch

import pandas as pd

from seepsight import workspace


class WorkspaceRestoreTests(unittest.TestCase):
    def test_restore_latest_rehydrates_analysis_and_price_history_tables(self):
        saved = {
            "analysis_id": "analysis-1",
            "summary": {
                "company_name": "Example Co",
                "currency": "NGN",
                "kind": "company",
                "dataset_group_id": "dataset-1",
                "run_log": {"currency": "NGN"},
            },
            "tables": {
                "findings": [{"finding_id": "F-1"}],
                "monthly": [{"month": "2026-01", "spend": 100}],
                "commodity_month": [{
                    "product": "Rice", "po_month": "2026-01",
                    "avg_po_unit_price": 50, "currency": "NGN",
                    "unit_of_measure": "kg",
                }],
                "supplemental__market_prices": [{
                    "product": "Rice", "market_price_date": "2026-01-15",
                    "market_price": 55, "currency": "NGN",
                    "unit_of_measure": "kg", "market_source": "Recorded source",
                }],
                "supplemental__price_history": [{
                    "product_id": "RICE-1", "price_date": "2026-01-15",
                    "unit_price": 50, "currency": "NGN", "unit": "kg",
                }],
            },
        }
        with patch.object(workspace.st, "session_state", {}), patch.object(
            workspace.firestore_db, "get_latest_analysis_workspace",
            return_value=saved,
        ):
            restored = workspace.restore_latest("company-1")

        self.assertEqual(restored["analysis_id"], "analysis-1")
        self.assertEqual(restored["company_id"], "company-1")
        self.assertEqual(restored["findings"].iloc[0]["finding_id"], "F-1")
        self.assertEqual(restored["monthly"].iloc[0]["spend"], 100)
        self.assertEqual(restored["commodity_month"].iloc[0]["avg_po_unit_price"], 50)
        self.assertEqual(
            restored["supplemental_tables"]["market_prices"].iloc[0]["market_price"], 55
        )
        self.assertEqual(
            restored["supplemental_tables"]["price_history"].iloc[0]["unit_price"], 50
        )

    def test_restore_latest_does_not_rehydrate_demo_or_unlinked_legacy_data(self):
        for summary in (
            {
                "company_name": "Sample",
                "kind": "demo",
                "dataset_group_id": "demo-dataset",
                "run_log": {},
            },
            {
                "company_name": "Legacy",
                "kind": "company",
                "dataset_group_id": "",
                "run_log": {},
            },
        ):
            saved = {
                "analysis_id": "analysis-legacy",
                "summary": summary,
                "tables": {"findings": [{"finding_id": "F-legacy"}]},
            }
            with self.subTest(summary=summary), patch.object(
                workspace.st, "session_state", {}
            ), patch.object(
                workspace.firestore_db, "get_latest_analysis_workspace",
                return_value=saved,
            ), patch.object(
                workspace.firestore_db, "get_company_analysis_workspaces",
                return_value=[],
            ):
                self.assertIsNone(workspace.restore_latest("company-1"))


if __name__ == "__main__":
    unittest.main()
