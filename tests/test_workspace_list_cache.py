"""Tests for the session-scoped company workspace-list cache."""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from seepsight import workspace


class CompanyWorkspaceListCacheTests(unittest.TestCase):
    def setUp(self):
        self.session = {}
        self.streamlit_patch = patch.object(
            workspace, "st", SimpleNamespace(session_state=self.session)
        )
        self.streamlit_patch.start()
        self.addCleanup(self.streamlit_patch.stop)

    def test_reuses_list_within_ttl_for_same_company(self):
        expected = [{"analysis_id": "a1"}]
        with patch.object(
            workspace.firestore_db,
            "get_company_analysis_workspaces",
            return_value=expected,
        ) as fetch:
            first = workspace._company_workspace_list("company-a")
            second = workspace._company_workspace_list("company-a")

        self.assertEqual(first, expected)
        self.assertEqual(second, expected)
        fetch.assert_called_once_with("company-a")

    def test_cache_is_separate_between_companies(self):
        with patch.object(
            workspace.firestore_db,
            "get_company_analysis_workspaces",
            side_effect=[
                [{"analysis_id": "a1"}],
                [{"analysis_id": "b1"}],
            ],
        ) as fetch:
            company_a = workspace._company_workspace_list("company-a")
            company_b = workspace._company_workspace_list("company-b")

        self.assertEqual(company_a[0]["analysis_id"], "a1")
        self.assertEqual(company_b[0]["analysis_id"], "b1")
        self.assertEqual(fetch.call_count, 2)


    def test_session_only_demo_pack_is_not_counted_as_persistent_data(self):
        self.session["seepsight_demo_mode"] = False
        self.session["seepsight_auth"] = {"company_id": "company-a"}
        self.session["mine"] = {
            "company_id": "company-a",
            "session_only": True,
            "findings": [],
        }
        with patch.object(workspace, "restore_latest", return_value=None) as restore:
            self.assertFalse(workspace.has_company_data())
            demo = workspace.current(allow_empty=True)
        self.assertEqual(restore.call_count, 2)
        self.assertTrue(demo["demo_mode"])
        self.assertEqual(demo["name"], "Seepsight Demo Workspace")
        self.assertIs(self.session["mine"], demo)

    def test_legacy_demo_kind_is_not_counted_as_persistent_company_data(self):
        self.session["seepsight_demo_mode"] = False
        self.session["seepsight_auth"] = {"company_id": "company-a"}
        self.session["mine"] = {
            "company_id": "company-a",
            "kind": "demo",
            "findings": [],
        }
        with patch.object(workspace, "restore_latest", return_value=None) as restore:
            self.assertFalse(workspace.has_company_data())
            demo = workspace.current(allow_empty=True)
        self.assertEqual(restore.call_count, 2)
        self.assertTrue(demo["demo_mode"])
        self.assertEqual(demo["name"], "Seepsight Demo Workspace")
        self.assertIs(self.session["mine"], demo)

    def test_existing_company_can_switch_to_demo_without_restoring_or_overwriting_data(self):
        self.session["seepsight_auth"] = {"company_id": "company-a"}
        self.session["seepsight_force_demo_workspace"] = "company-a"
        with patch.object(workspace, "restore_latest") as restore:
            demo = workspace.current(allow_empty=True)
        restore.assert_not_called()
        self.assertTrue(demo["demo_mode"])
        self.assertEqual(demo["company_id"], "company-a")

    def test_demo_case_updates_stay_in_session_without_firestore_writes(self):
        import pandas as pd

        self.session["seepsight_auth"] = {"company_id": "company-a"}
        self.session["mine"] = {
            "company_id": "company-a",
            "kind": "demo",
            "demo_mode": True,
            "dataset_group_id": "seepsight-demo-v1",
            "findings": pd.DataFrame([{"finding_id": "DEMO-001"}]),
        }
        with patch.object(workspace.case_store, "get_company_cases") as fetch, patch.object(
            workspace.case_store, "save_company_case"
        ) as save:
            cases = workspace.cases()
            case = cases["DEMO-001"]
            case["status"] = "Investigating"
            workspace.save_case("DEMO-001", case)

        self.assertEqual(cases["DEMO-001"]["status"], "Investigating")
        fetch.assert_not_called()
        save.assert_not_called()

    def test_demo_workspace_cannot_be_persisted_as_company_data(self):
        pack = {
            "company_id": "company-a",
            "kind": "demo",
            "demo_mode": True,
        }
        with self.assertRaises(PermissionError):
            workspace.persist(pack, "seepsight-demo-v1")

    def test_restore_latest_rejects_legacy_demo_analysis(self):
        saved = {
            "analysis_id": "demo-analysis",
            "summary": {"kind": "demo", "company_name": "Old Demo"},
            "tables": {},
        }
        self.session["seepsight_auth"] = {"company_id": "company-a", "company_name": "Company A"}
        with patch.object(
            workspace.firestore_db,
            "get_latest_analysis_workspace",
            return_value=saved,
        ), patch.object(
            workspace.firestore_db,
            "get_company_analysis_workspaces",
            return_value=[],
        ):
            self.assertIsNone(workspace.restore_latest("company-a"))
        self.assertFalse(self.session.get("_workspace_restore_cache"))

    def test_unlinked_legacy_analysis_is_not_restored_as_company_data(self):
        saved = {
            "analysis_id": "legacy-analysis",
            "summary": {"company_name": "Old workspace"},
            "tables": {},
        }
        self.session["seepsight_auth"] = {"company_id": "company-a"}
        with patch.object(
            workspace.firestore_db,
            "get_latest_analysis_workspace",
            return_value=saved,
        ), patch.object(
            workspace.firestore_db,
            "get_company_analysis_workspaces",
            return_value=[],
        ):
            self.assertIsNone(workspace.restore_latest("company-a"))
        self.assertFalse(self.session.get("_workspace_restore_cache"))

    def test_named_legacy_workspaces_are_hidden_without_deleting_records(self):
        self.session["seepsight_auth"] = {"company_id": "company-a", "company_name": "Company A"}
        for label in ("Damola Jalal", "Zamana"):
            saved = {
                "analysis_id": "legacy-" + label.lower().replace(" ", "-"),
                "summary": {"kind": "company", "company_name": label, "dataset_group_id": "group-legacy"},
                "tables": {},
            }
            with patch.object(
                workspace.firestore_db,
                "get_latest_analysis_workspace",
                return_value=saved,
            ), patch.object(
                workspace.firestore_db,
                "get_company_analysis_workspaces",
                return_value=[],
            ):
                self.assertIsNone(workspace.restore_latest("company-a"))

    def test_workspace_picker_does_not_fetch_saved_analyses_on_initial_load(self):
        fake_streamlit = SimpleNamespace(
            session_state=self.session,
            caption=lambda *args, **kwargs: None,
            write=lambda *args, **kwargs: None,
            button=lambda *args, **kwargs: False,
        )
        self.session["seepsight_auth"] = {
            "company_id": "company-a",
            "company_name": "Company A",
        }
        with patch.object(workspace, "st", fake_streamlit), patch.object(
            workspace.firestore_db,
            "get_company_analysis_workspaces",
        ) as fetch:
            workspace.workspace_picker()

        fetch.assert_not_called()

    def test_legacy_demo_flag_does_not_hide_saved_company_workspaces(self):
        self.session["seepsight_demo_mode"] = True
        expected = [{"analysis_id": "company-analysis"}]
        with patch.object(
            workspace.firestore_db,
            "get_company_analysis_workspaces",
            return_value=expected,
        ) as fetch:
            self.assertEqual(workspace._company_workspace_list("company-a"), expected)
        fetch.assert_called_once_with("company-a")

    def test_legacy_demo_flag_does_not_block_company_workspace_restore(self):
        self.session["seepsight_demo_mode"] = True
        self.session["seepsight_auth"] = {"company_id": "company-a", "company_name": "Company A"}
        saved_company = {
            "analysis_id": "company-analysis",
            "summary": {"kind": "company", "company_name": "Company A", "dataset_group_id": "group-a"},
            "tables": {},
        }
        with patch.object(
            workspace.firestore_db,
            "get_latest_analysis_workspace",
            return_value=saved_company,
        ):
            restored = workspace.restore_latest("company-a")
        self.assertEqual(restored["analysis_id"], "company-analysis")

    def test_workspace_picker_keeps_saved_analysis_controls_available(self):
        self.session["seepsight_demo_mode"] = True
        self.session["seepsight_auth"] = {
            "company_id": "company-a",
            "company_name": "Company A",
        }
        buttons = []
        fake_streamlit = SimpleNamespace(
            session_state=self.session,
            caption=lambda *args, **kwargs: None,
            write=lambda *args, **kwargs: None,
            button=lambda label, **kwargs: buttons.append(label) or False,
        )
        with patch.object(workspace, "st", fake_streamlit):
            workspace.workspace_picker()
        self.assertIn("Browse saved analyses", buttons)

    def test_successful_workspace_save_invalidates_company_cache(self):
        self.session["_workspace_list_cache"] = {
            "company-a": {"fetched_at": 1, "items": [{"analysis_id": "old"}]},
            "company-b": {"fetched_at": 1, "items": [{"analysis_id": "other"}]},
        }
        pack = {
            "company_id": "company-a",
            "name": "Company A",
            "cur": "NGN",
            "log": {},
            "kind": "company",
            "findings": None,
            "evidence": None,
            "exposure": None,
            "monthly": None,
            "supplier_month": None,
            "risk": None,
            "explanations": None,
            "scorecard": None,
        }
        with patch.object(
            workspace.firestore_db,
            "save_analysis_workspace",
            return_value="analysis-new",
        ):
            result = workspace.persist(pack, "analysis-new")

        self.assertEqual(result, "analysis-new")
        self.assertNotIn("company-a", self.session["_workspace_list_cache"])
        self.assertIn("company-b", self.session["_workspace_list_cache"])


if __name__ == "__main__":
    unittest.main()
