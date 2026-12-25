import unittest
import pandas as pd

from seepsight.engine import onboard_tables


class SupplierMasterAmbiguityTests(unittest.TestCase):
    def test_conflicting_supplier_master_statuses_are_not_arbitrarily_joined(self):
        orders = pd.DataFrame([{
            "po_id": "PO-1",
            "supplier_id": "SUP-1",
            "supplier": "Acme",
            "po_date": "2026-01-10",
            "ordered_qty": 5,
            "po_unit_price": 100,
        }])
        suppliers = pd.DataFrame([
            {"supplier_id": "SUP-1", "supplier": "Acme", "supplier_status": "Approved"},
            {"supplier_id": "SUP-1", "supplier": "Acme", "supplier_status": "Suspended"},
        ])

        result = onboard_tables(
            {"orders": orders, "suppliers": suppliers},
            verbose=False,
            with_ml=False,
        )

        assert "Purchase from unapproved supplier" not in set(result["findings"]["finding_type"])
