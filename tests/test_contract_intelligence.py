import unittest

import pandas as pd

from seepsight.contract_intelligence import analyse_contracts, format_contract_intelligence


class ContractIntelligenceTests(unittest.TestCase):
    def test_contract_status_and_supplier_scoped_po_linkage(self):
        contracts = pd.DataFrame([
            {"contract_id": "C-1", "supplier_id": "S-1",
             "contract_start_date": "2026-01-01", "contract_end_date": "2026-12-31"},
            {"contract_id": "C-2", "supplier_id": "S-2",
             "contract_start_date": "2025-01-01", "contract_end_date": "2025-12-31"},
            {"contract_id": "C-3", "supplier_id": "S-3",
             "contract_start_date": "2027-01-01", "contract_end_date": "2027-12-31"},
            {"contract_id": "C-4", "supplier_id": "S-4",
             "contract_start_date": None, "contract_end_date": "2026-12-31"},
        ])
        orders = pd.DataFrame([
            {"po_id": "PO-1", "contract_id": "C-1", "supplier_id": "S-1"},
            {"po_id": "PO-2", "contract_id": "C-1", "supplier_id": "S-1"},
            {"po_id": "PO-3", "contract_id": "C-1", "supplier_id": "S-WRONG"},
            {"po_id": "PO-4", "contract_id": "MISSING", "supplier_id": "S-5"},
            {"po_id": "PO-5", "contract_id": "", "supplier_id": "S-6"},
        ])
        result = analyse_contracts(contracts, orders, as_of="2026-06-30")
        self.assertEqual(result["metrics"]["active"], 1)
        self.assertEqual(result["metrics"]["expired"], 1)
        self.assertEqual(result["metrics"]["not_yet_effective"], 1)
        self.assertEqual(result["metrics"]["unknown_dates"], 1)
        self.assertEqual(result["metrics"]["linked_pos"], 2)
        self.assertEqual(result["metrics"]["orders_without_contract_id"], 1)
        self.assertEqual(result["metrics"]["unmatched_contract_references"], 1)
        self.assertIn("not legal confirmation", format_contract_intelligence(result))

    def test_conflicting_duplicate_contract_id_is_ambiguous(self):
        contracts = pd.DataFrame([
            {"contract_id": "C-1", "supplier_id": "S-1",
             "contract_start_date": "2026-01-01", "contract_end_date": "2026-12-31"},
            {"contract_id": "C-1", "supplier_id": "S-2",
             "contract_start_date": "2026-01-01", "contract_end_date": "2026-12-31"},
        ])
        result = analyse_contracts(contracts, as_of="2026-06-30")
        self.assertEqual(result["metrics"]["ambiguous_contract_ids"], 1)
        self.assertEqual(result["table"].iloc[0]["status"], "Ambiguous")

    def test_missing_register_or_missing_contract_ids_are_not_inferred(self):
        result = analyse_contracts(pd.DataFrame(), pd.DataFrame([
            {"po_id": "PO-1", "contract_id": "C-1"},
        ]))
        self.assertEqual(result["metrics"]["contracts"], 0)
        self.assertIn("cannot be assessed", result["summary"])


if __name__ == "__main__":
    unittest.main()
