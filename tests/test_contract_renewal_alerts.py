import unittest

import pandas as pd

from seepsight.contract_renewal_alerts import monitor_contract_renewals, format_renewal_alerts


class ContractRenewalAlertTests(unittest.TestCase):
    def test_alert_uses_explicit_notice_days(self):
        contracts = pd.DataFrame([
            {"contract_id": "C-1", "supplier": "Supplier A",
             "contract_end_date": "2026-07-15", "renewal_notice_days": 60},
            {"contract_id": "C-2", "supplier": "Supplier B",
             "contract_end_date": "2026-12-31", "renewal_notice_days": 30},
        ])
        result = monitor_contract_renewals(contracts, as_of="2026-06-01")
        self.assertEqual(result["metrics"]["renewal_alerts"], 1)
        self.assertEqual(result["table"].iloc[0]["contract_id"], "C-1")
        self.assertEqual(result["table"].iloc[0]["days_remaining"], 44)
        self.assertIn("No default renewal notice period is assumed", format_renewal_alerts(result))

    def test_alert_uses_explicit_notice_date(self):
        contracts = pd.DataFrame([
            {"contract_id": "C-1", "contract_end_date": "2026-08-31",
             "renewal_notice_date": "2026-06-01"},
        ])
        result = monitor_contract_renewals(contracts, as_of="2026-06-15")
        self.assertEqual(result["metrics"]["renewal_alerts"], 1)
        self.assertIn("Configured notice date", result["table"].iloc[0]["notice_basis"])

    def test_missing_notice_configuration_does_not_assume_default(self):
        contracts = pd.DataFrame([
            {"contract_id": "C-1", "contract_end_date": "2026-06-30"},
        ])
        result = monitor_contract_renewals(contracts, as_of="2026-06-01")
        self.assertEqual(result["metrics"]["renewal_alerts"], 0)
        self.assertEqual(result["metrics"]["unconfigured_notice"], 1)

    def test_expired_contract_is_not_a_renewal_alert(self):
        contracts = pd.DataFrame([
            {"contract_id": "C-1", "contract_end_date": "2026-05-31",
             "renewal_notice_days": 60},
        ])
        result = monitor_contract_renewals(contracts, as_of="2026-06-01")
        self.assertEqual(result["metrics"]["expired"], 1)
        self.assertEqual(result["metrics"]["renewal_alerts"], 0)

    def test_conflicting_duplicate_contract_records_are_withheld(self):
        contracts = pd.DataFrame([
            {"contract_id": "C-1", "contract_end_date": "2026-08-31",
             "renewal_notice_days": 30},
            {"contract_id": "C-1", "contract_end_date": "2026-09-30",
             "renewal_notice_days": 30},
        ])
        result = monitor_contract_renewals(contracts, as_of="2026-08-01")
        self.assertEqual(result["metrics"]["ambiguous_contracts"], 1)
        self.assertEqual(result["metrics"]["renewal_alerts"], 0)


if __name__ == "__main__":
    unittest.main()
