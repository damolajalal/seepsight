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
        pack = {
            "company_id": "company-a",
            "name": "Company A",
            "cur": "NGN",
            "log": {},
            "supplemental_tables": {"budgets": budgets, "inventory": inventory},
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


if __name__ == "__main__":
    unittest.main()
