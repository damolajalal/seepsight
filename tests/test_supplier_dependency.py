import unittest
import pandas as pd
from seepsight.supplier_dependency import analyse_supplier_dependency, format_supplier_dependency


class SupplierDependencyTests(unittest.TestCase):
    def setUp(self):
        self.orders=pd.DataFrame([
            {"po_id":"P1","supplier_id":"S1","supplier":"Alpha","currency":"NGN","po_total_amount":700},
            {"po_id":"P2","supplier_id":"S1","supplier":"Alpha","currency":"NGN","po_total_amount":300},
            {"po_id":"P3","supplier_id":"S2","supplier":"Beta","currency":"NGN","po_total_amount":500},
            {"po_id":"P4","supplier_id":"S3","supplier":"Gamma","currency":"USD","po_total_amount":500},
            {"po_id":"P5","supplier_id":"S4","supplier":"Delta","currency":"USD","po_total_amount":500},
        ])

    def test_currency_isolated_concentration(self):
        result=analyse_supplier_dependency(self.orders)
        summary=result["currency_summary"].set_index("currency")
        self.assertEqual(summary.loc["NGN","recorded_spend"],1500)
        self.assertAlmostEqual(summary.loc["NGN","top_supplier_share"],1000/1500)
        self.assertEqual(summary.loc["USD","recorded_spend"],1000)
        self.assertAlmostEqual(summary.loc["USD","top_supplier_share"],0.5)

    def test_duplicate_po_identifiers_excluded_not_double_counted(self):
        orders=pd.concat([self.orders,self.orders.iloc[[0]]],ignore_index=True)
        result=analyse_supplier_dependency(orders)
        self.assertEqual(result["included_rows"],4)
        self.assertEqual(result["duplicate_po_rows_excluded"],2)
        self.assertEqual(result["excluded_rows"],2)

    def test_missing_supplier_or_currency_rows_are_excluded(self):
        orders=self.orders.copy()
        orders.loc[0,"supplier_id"]=None
        orders.loc[1,"currency"]=None
        result=analyse_supplier_dependency(orders)
        self.assertEqual(result["included_rows"],3)
        self.assertEqual(result["excluded_rows"],2)

    def test_invalid_amounts_are_not_treated_as_zero_spend(self):
        orders=self.orders.copy()
        orders["po_total_amount"]=orders["po_total_amount"].astype(object)
        orders.loc[0,"po_total_amount"]="unknown"
        orders.loc[1,"po_total_amount"]=-5
        result=analyse_supplier_dependency(orders)
        self.assertEqual(result["included_rows"],3)
        self.assertEqual(result["excluded_rows"],2)

    def test_missing_required_columns_is_inconclusive(self):
        result=analyse_supplier_dependency(self.orders.drop(columns="supplier_id"))
        self.assertEqual(result["status"],"insufficient_data")
        self.assertIn("supplier_id",result["missing_fields"])

    def test_formatter_discloses_limits_and_screening_thresholds(self):
        result=analyse_supplier_dependency(self.orders)
        output=format_supplier_dependency(result).casefold()
        self.assertIn("not proof of supplier failure",output)
        self.assertIn("screening thresholds",output)
        self.assertIn("no exchange-rate conversion",output)


if __name__=="__main__":
    unittest.main()
