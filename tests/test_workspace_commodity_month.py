"""Regression tests for analysis workspace table handoff."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

from seepsight import workspace


class WorkspaceCommodityMonthTests(unittest.TestCase):
    def test_load_pack_reads_commodity_month_csv(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "run_log.json").write_text(
                json.dumps({"currency": "NGN"}), encoding="utf-8"
            )
            pd.DataFrame(
                [{"commodity": "Rice", "month": "2026-01", "orders": 3}]
            ).to_csv(Path(folder, "commodity_month.csv"), index=False)

            pack = workspace.load_pack(folder, "Test Company", "company")

        self.assertEqual(
            pack["commodity_month"].to_dict("records"),
            [{"commodity": "Rice", "month": "2026-01", "orders": 3}],
        )

    def test_persist_includes_commodity_month_rows(self):
        pack = {
            "company_id": "company-a",
            "name": "Test Company",
            "commodity_month": pd.DataFrame(
                [{"commodity": "Rice", "month": "2026-01", "orders": 3}]
            ),
        }
        with patch.object(
            workspace.firestore_db, "save_analysis_workspace", return_value="analysis-a"
        ) as save, patch.object(
            workspace, "_invalidate_workspace_list_cache"
        ), patch.object(
            workspace, "_invalidate_workspace_restore_cache"
        ):
            result = workspace.persist(pack, "analysis-a")

        self.assertEqual(result, "analysis-a")
        saved_tables = save.call_args.args[3]
        self.assertEqual(
            saved_tables["commodity_month"],
            [{"commodity": "Rice", "month": "2026-01", "orders": 3}],
        )


if __name__ == "__main__":
    unittest.main()
