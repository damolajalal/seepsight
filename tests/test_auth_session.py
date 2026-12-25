"""Tests for authenticated session refresh and company binding."""

import unittest
from unittest.mock import patch

import firebase_admin
from firebase_admin import auth as firebase_auth

from seepsight import auth


class VerifiedSessionTests(unittest.TestCase):
    def setUp(self):
        self.account = {
            "uid": "user-a",
            "email": "user-a@example.com",
            "id_token": "old-id-token",
            "refresh_token": "refresh-token",
        }
        self.client_patch = patch(
            "seepsight.firestore_db.get_firestore_client",
            return_value=object(),
        )
        self.client_patch.start()
        self.addCleanup(self.client_patch.stop)
        self.token_patch = patch.object(
            firebase_auth,
            "verify_id_token",
            return_value={
                "uid": "user-a",
                "email": "user-a@example.com",
                "email_verified": True,
            },
        )
        self.token_patch.start()
        self.addCleanup(self.token_patch.stop)


    def test_logout_clears_company_workspace_and_restore_state(self):
        session = {
            "seepsight_auth": {"company_id": "company-a"},
            "mine": {"company_id": "company-a"},
            "_workspace_restore_cache": {
                ("company-a", "__latest__"): {"pack": {"company_id": "company-a"}}
            },
            "_show_saved_analysis_picker": True,
            "seepsight_force_demo_workspace": "company-a",
            "unrelated_ui_preference": "keep",
        }
        with patch.object(auth.st, "session_state", session), patch.object(
            auth.st, "rerun"
        ) as rerun:
            auth.logout()

        self.assertNotIn("seepsight_auth", session)
        self.assertNotIn("mine", session)
        self.assertNotIn("_workspace_restore_cache", session)
        self.assertNotIn("_show_saved_analysis_picker", session)
        self.assertNotIn("seepsight_force_demo_workspace", session)
        self.assertEqual(session["unrelated_ui_preference"], "keep")
        rerun.assert_called_once()

    def test_verified_session_uses_authoritative_company_membership(self):
        company = {
            "uid": "user-a",
            "company_id": "company-a",
            "company_name": "Company A",
            "role": "owner",
            "email": "user-a@example.com",
        }
        with patch.object(auth.company_store, "get_company_for_user", return_value=company):
            result = auth._verified_account(self.account)
        self.assertEqual(result["company_id"], "company-a")
        self.assertEqual(result["email"], "user-a@example.com")

    def test_verified_session_rejects_membership_email_mismatch(self):
        company = {
            "uid": "user-a",
            "company_id": "company-a",
            "company_name": "Company A",
            "role": "owner",
            "email": "different@example.com",
        }
        with patch.object(auth.company_store, "get_company_for_user", return_value=company):
            self.assertIsNone(auth._verified_account(self.account))

    def test_verified_session_rejects_missing_membership(self):
        with patch.object(
            auth.company_store, "get_company_for_user",
            side_effect=PermissionError("no membership"),
        ):
            self.assertIsNone(auth._verified_account(self.account))


if __name__ == "__main__":
    unittest.main()
