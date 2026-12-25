import unittest
import pandas as pd
from seepsight.budget_guard import assess_budget_guard, format_budget_guard


class BudgetGuardTests(unittest.TestCase):
    def inputs(self):
        orders=pd.DataFrame([
            {"po_id":"PO-1","po_date":"2026-09-03","currency":"NGN","po_total_amount":700},
            {"po_id":"PO-2","po_date":"2026-09-10","currency":"NGN","po_total_amount":500},
            {"po_id":"PO-3","po_date":"2026-09-12","currency":"USD","po_total_amount":900},
        ])
        budgets=pd.DataFrame([
            {"budget_id":"B1","budget_amount":1000,"period_start":"2026-09-01","period_end":"2026-09-30","budget_status":"Approved","currency":"NGN"},
            {"budget_id":"B2","budget_amount":1000,"period_start":"2026-09-01","period_end":"2026-09-30","budget_status":"Draft","currency":"USD"},
        ])
        return orders,budgets

    def test_only_explicitly_approved_budget_is_used(self):
        orders,budgets=self.inputs()
        result=assess_budget_guard(orders,budgets)
        self.assertEqual(result["status"],"review_required")
        self.assertEqual(len(result["findings"]),1)
        row=result["findings"].iloc[0]
        self.assertEqual(row["budget_id"],"B1")
        self.assertEqual(row["committed_amount"],1200)
        self.assertEqual(row["overrun_amount"],200)

    def test_unapproved_budget_does_not_trigger(self):
        orders,budgets=self.inputs()
        budgets["budget_status"]="Draft"
        result=assess_budget_guard(orders,budgets)
        self.assertEqual(result["status"],"no_overrun_detected")
        self.assertTrue(result["findings"].empty)

    def test_currency_is_not_mixed(self):
        orders,budgets=self.inputs()
        budgets=budgets.iloc[[0]].copy()
        result=assess_budget_guard(orders,budgets)
        self.assertEqual(result["findings"].iloc[0]["committed_amount"],1200)

    def test_quantity_times_unit_price_is_labelled_estimated(self):
        orders,budgets=self.inputs()
        orders=orders.drop(columns="po_total_amount")
        orders["ordered_qty"]=[10,5,1]
        orders["po_unit_price"]=[70,100,900]
        result=assess_budget_guard(orders,budgets)
        self.assertIn("estimated",result["findings"].iloc[0]["commitment_basis"])

    def test_missing_fields_report_insufficient_data(self):
        orders,budgets=self.inputs()
        result=assess_budget_guard(orders.drop(columns="po_date"),budgets)
        self.assertEqual(result["status"],"insufficient_data")
        self.assertIn("po_date",result["coverage"]["missing_order_fields"])

    def test_overrun_is_not_called_loss_or_paid_spend(self):
        orders,budgets=self.inputs()
        answer=format_budget_guard(assess_budget_guard(orders,budgets)).casefold()
        self.assertIn("not proof",answer)
        self.assertIn("does not measure invoices paid",answer)


if __name__=="__main__":
    unittest.main()
