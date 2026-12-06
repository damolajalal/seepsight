"""Tests for retaining supplemental procurement tables in company workspaces."""

import unittest
from unittest.mock import patch

import pandas as pd

from seepsight import workspace


class SupplementalWorkspaceTests(unittest.TestCase):
    def test_from_result_keeps_supplemental_tables(self):
        source = pd.DataFrame([{"budget_id": "B-1", "budget_amount": 5000}])
        pack = {"name": "Company A", "kind": "company", "cur": "NGN", "log": {}}
        with patch.object(workspace.engine, "build_data_pack"), patch.object(
            workspace, "load_pack", return_value=pack
        ):
            result = workspace.from_result(
                {"supplemental_tables": {"budgets": source}},
                "Company A",
                "company-a",
            )
        self.assertIn("budgets", result["supplemental_tables"])
        pd.testing.assert_frame_equal(result["supplemental_tables"]["budgets"], source)
        self.assertEqual(result["company_id"], "company-a")

    def test_persist_includes_supplemental_tables(self):
        budgets = pd.DataFrame([{"budget_id": "B-1", "budget_amount": 5000}])
        inventory = pd.DataFrame([{"product_id": "P-1", "stock_on_hand": 8}])
        market_prices = pd.DataFrame([{"product": "Maize", "market_price": 120000, "currency": "NGN"}])
        pack = {
            "company_id": "company-a",
            "name": "Company A",
            "cur": "NGN",
            "log": {},
            "supplemental_tables": {"budgets": budgets, "inventory": inventory, "market_prices": market_prices},
        }
        with patch.object(
            workspace.firestore_db, "save_analysis_workspace", return_value="analysis-1"
        ) as save, patch.object(
            workspace, "_invalidate_workspace_list_cache"
        ), patch.object(
            workspace, "_invalidate_workspace_restore_cache"
        ):
            result = workspace.persist(pack, "analysis-1")
        self.assertEqual(result, "analysis-1")
        tables = save.call_args.args[3]
        self.assertEqual(tables["supplemental__budgets"][0]["budget_id"], "B-1")
        self.assertEqual(tables["supplemental__inventory"][0]["product_id"], "P-1")
        self.assertEqual(tables["supplemental__market_prices"][0]["product"], "Maize")

    def test_restore_latest_rebuilds_supplemental_tables(self):
        saved = {
            "analysis_id": "analysis-1",
            "summary": {
                "company_name": "Company A",
                "currency": "NGN",
                "kind": "company",
                "dataset_group_id": "dataset-group-1",
            },
            "tables": {
                "findings": [], "evidence": [], "exposure": [], "monthly": [],
                "supplier_month": [], "commodity_month": [], "risk": [],
                "explanations": [], "scorecard": [],
                "supplemental__budgets": [
                    {"budget_id": "B-1", "budget_amount": 5000}
                ],
                "supplemental__inventory": [
                    {"product_id": "P-1", "stock_on_hand": 8}
                ],
                "supplemental__market_prices": [
                    {"product": "Maize", "market_price": 120000, "currency": "NGN"}
                ],
            },
        }
        with patch.dict(workspace.st.session_state, {}, clear=True), patch.object(
            workspace.firestore_db, "get_latest_analysis_workspace", return_value=saved
        ):
            restored = workspace.restore_latest("company-a", "analysis-1")

        self.assertEqual(restored["company_id"], "company-a")
        self.assertEqual(restored["dataset_group_id"], "dataset-group-1")
        self.assertEqual(
            restored["supplemental_tables"]["budgets"].iloc[0]["budget_id"], "B-1"
        )
        self.assertEqual(
            restored["supplemental_tables"]["inventory"].iloc[0]["product_id"], "P-1"
        )
        self.assertEqual(
            restored["supplemental_tables"]["market_prices"].iloc[0]["product"], "Maize"
        )


if __name__ == "__main__":
    unittest.main()
