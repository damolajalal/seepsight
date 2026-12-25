"""Company-scoped restoration and cache isolation tests."""

from unittest.mock import patch

import pandas as pd

from seepsight import workspace


def _saved(company_name, analysis_id):
    return {
        "analysis_id": analysis_id,
        "summary": {
            "company_name": company_name,
            "kind": "company",
            "currency": "NGN",
            "dataset_group_id": f"group-{analysis_id}",
            "run_log": {},
        },
        "tables": {
            "findings": [{"finding_id": f"{analysis_id}-finding"}],
            "evidence": [{"po_id": f"{analysis_id}-po"}],
            "monthly": [],
            "commodity_month": [{"product": "Rice", "po_month": "2026-01", "avg_po_unit_price": 1250}],
            "supplier_month": [{"supplier": "Supplier A", "po_month": "2026-01", "orders": 3}],
        },
    }


def test_restore_cache_is_scoped_to_company_and_analysis():
    session = {"_workspace_restore_cache": {}}
    saved = {
        ("company-a", None): _saved("Company A", "analysis-a"),
        ("company-b", None): _saved("Company B", "analysis-b"),
    }

    with patch.object(workspace.st, "session_state", session), patch.object(
        workspace.firestore_db,
        "get_latest_analysis_workspace",
        side_effect=lambda company_id, analysis_id=None: saved[(company_id, analysis_id)],
    ):
        company_a = workspace.restore_latest("company-a")
        company_b = workspace.restore_latest("company-b")
        company_a_again = workspace.restore_latest("company-a")

    assert company_a["company_id"] == "company-a"
    assert company_b["company_id"] == "company-b"
    assert company_a["findings"].iloc[0]["finding_id"] == "analysis-a-finding"
    assert company_b["findings"].iloc[0]["finding_id"] == "analysis-b-finding"
    assert company_a_again is company_a
    assert set(session["_workspace_restore_cache"]) == {
        ("company-a", "__latest__"),
        ("company-b", "__latest__"),
    }


def test_malformed_restore_cache_timestamp_is_discarded_and_refetched():
    session = {
        "_workspace_restore_cache": {
            ("company-a", "__latest__"): {
                "fetched_at": "not-a-timestamp",
                "pack": {"company_id": "company-a", "findings": pd.DataFrame()},
            }
        }
    }
    saved = _saved("Company A", "analysis-a")

    with patch.object(workspace.st, "session_state", session), patch.object(
        workspace.firestore_db,
        "get_latest_analysis_workspace",
        return_value=saved,
    ) as fetch:
        restored = workspace.restore_latest("company-a")

    fetch.assert_called_once_with("company-a", analysis_id=None)
    assert restored["analysis_id"] == "analysis-a"


def test_malformed_saved_workspace_is_ignored_without_dataframe_crash():
    session = {"_workspace_restore_cache": {}}
    malformed = {
        "analysis_id": "analysis-a",
        "summary": {"company_name": "Company A", "dataset_group_id": "group-a"},
        "tables": {"findings": "not-a-row-list"},
    }

    with patch.object(workspace.st, "session_state", session), patch.object(
        workspace.firestore_db,
        "get_latest_analysis_workspace",
        return_value=malformed,
    ), patch.object(
        workspace.firestore_db,
        "get_company_analysis_workspaces",
        return_value=[],
    ):
        restored = workspace.restore_latest("company-a")

    assert restored is None
    assert session["_workspace_restore_cache"] == {}


def test_latest_restore_skips_malformed_analysis_list_entries():
    session = {"_workspace_restore_cache": {}}
    valid = _saved("Company A", "analysis-good")
    with patch.object(workspace.st, "session_state", session), patch.object(
        workspace.firestore_db,
        "get_latest_analysis_workspace",
        side_effect=[None, valid],
    ), patch.object(
        workspace.firestore_db,
        "get_company_analysis_workspaces",
        return_value=[None, "bad-entry", {}, {"analysis_id": "analysis-good"}],
    ):
        restored = workspace.restore_latest("company-a")

    assert restored["analysis_id"] == "analysis-good"
    assert restored["company_id"] == "company-a"


def test_company_switch_discards_previous_company_pack_before_restore():
    session = {
        "seepsight_auth": {"company_id": "company-b", "company_name": "Company B"},
        "mine": {
            "company_id": "company-a",
            "kind": "company",
            "findings": pd.DataFrame([{"finding_id": "company-a-secret"}]),
        },
    }
    restored = {
        "company_id": "company-b",
        "kind": "company",
        "findings": pd.DataFrame([{"finding_id": "company-b-finding"}]),
    }

    with patch.object(workspace.st, "session_state", session), patch.object(
        workspace, "restore_latest", return_value=restored
    ) as restore:
        assert workspace.has_company_data() is True

    restore.assert_called_once_with("company-b")
    assert session["mine"]["company_id"] == "company-b"
    assert session["mine"]["findings"].iloc[0]["finding_id"] == "company-b-finding"


def test_restore_rejects_unlinked_legacy_workspace_without_caching():
    session = {"_workspace_restore_cache": {}}
    legacy = {
        "analysis_id": "legacy",
        "summary": {
            "company_name": "Company A",
            "kind": "company",
            "currency": "NGN",
            "dataset_group_id": "",
            "run_log": {},
        },
        "tables": {"findings": [{"finding_id": "legacy-finding"}]},
    }

    with patch.object(workspace.st, "session_state", session), patch.object(
        workspace.firestore_db,
        "get_latest_analysis_workspace",
        return_value=legacy,
    ):
        restored = workspace.restore_latest("company-a")

    assert restored is None
    assert session["_workspace_restore_cache"] == {}


def test_restored_company_pack_reconstructs_primary_and_supplemental_tables():
    session = {"_workspace_restore_cache": {}}
    saved = _saved("Company A", "analysis-a")
    saved["tables"]["supplemental__budgets"] = [
        {"budget_id": "B-1", "budget_amount": 1000}
    ]

    with patch.object(workspace.st, "session_state", session), patch.object(
        workspace.firestore_db,
        "get_latest_analysis_workspace",
        return_value=saved,
    ):
        restored = workspace.restore_latest("company-a")

    assert isinstance(restored["findings"], pd.DataFrame)
    assert restored["findings"].iloc[0]["finding_id"] == "analysis-a-finding"
    assert restored["supplemental_tables"]["budgets"].iloc[0]["budget_id"] == "B-1"
    assert restored["commodity_month"].iloc[0]["product"] == "Rice"
    assert restored["commodity_month"].iloc[0]["avg_po_unit_price"] == 1250
    assert restored["supplier_month"].iloc[0]["supplier"] == "Supplier A"
    assert restored["supplier_month"].iloc[0]["orders"] == 3
    assert restored["analysis_id"] == "analysis-a"
