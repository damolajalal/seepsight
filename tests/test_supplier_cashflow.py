import unittest
import pandas as pd
from seepsight.supplier_cashflow import analyse_supplier_cashflow, format_supplier_cashflow


class SupplierCashflowTests(unittest.TestCase):
    def inputs(self):
        invoices=pd.DataFrame([
            {"invoice_id":"I-1","supplier_id":"S1","supplier":"Alpha","invoice_amount":1000,"currency":"NGN","invoice_date":"2026-01-01","due_date":"2026-01-10","invoice_status":"Approved"},
            {"invoice_id":"I-2","supplier_id":"S2","supplier":"Beta","invoice_amount":500,"currency":"USD","invoice_date":"2026-01-02","due_date":"2026-01-20","invoice_status":"Open"},
            {"invoice_id":"I-3","supplier_id":"S1","supplier":"Alpha","invoice_amount":200,"currency":"NGN","invoice_date":"2026-01-02","due_date":"2026-01-15","invoice_status":"Draft"},
        ])
        payments=pd.DataFrame([
            {"invoice_id":"I-1","supplier_id":"S1","currency":"NGN","payment_amount":400,"payment_status":"Completed"},
            {"invoice_id":"I-1","supplier_id":"S1","currency":"NGN","payment_amount":100,"payment_status":"Pending"},
            {"invoice_id":"I-2","supplier_id":"S2","currency":"USD","payment_amount":500,"payment_status":"Settled"},
        ])
        return invoices,payments

    def test_open_invoice_partial_payment_and_overdue(self):
        inv,pay=self.inputs()
        result=analyse_supplier_cashflow(inv,pay,as_of_date="2026-01-18")
        rows=result["rows"].set_index("invoice_id")
        self.assertEqual(rows.loc["I-1","paid_amount"],400)
        self.assertEqual(rows.loc["I-1","outstanding_amount"],600)
        self.assertEqual(rows.loc["I-1","cashflow_status"],"Overdue")
        self.assertEqual(rows.loc["I-2","cashflow_status"],"Paid")
        self.assertNotIn("I-3",rows.index)

    def test_currency_separation(self):
        inv,pay=self.inputs()
        result=analyse_supplier_cashflow(inv,pay,as_of_date="2026-01-05")
        self.assertEqual(set(result["summary"]["currency"]),{"NGN","USD"})

    def test_pending_payment_is_not_settled(self):
        inv,pay=self.inputs()
        pay=pay.iloc[[1]].copy()
        result=analyse_supplier_cashflow(inv,pay,as_of_date="2026-01-05")
        row=result["rows"].set_index("invoice_id").loc["I-1"]
        self.assertEqual(row["paid_amount"],0)

    def test_payment_rows_without_status_are_not_counted_as_settled(self):
        inv,pay=self.inputs()
        pay=pay.drop(columns="payment_status")
        result=analyse_supplier_cashflow(inv,pay,as_of_date="2026-01-05")
        row=result["rows"].set_index("invoice_id").loc["I-1"]
        self.assertEqual(row["paid_amount"],0)
    def test_duplicate_invoice_ids_excluded(self):
        inv,pay=self.inputs()
        inv=pd.concat([inv,inv.iloc[[0]]],ignore_index=True)
        result=analyse_supplier_cashflow(inv,pay,as_of_date="2026-01-05")
        self.assertNotIn("I-1",result["rows"]["invoice_id"].tolist())
        self.assertGreater(result["unresolved_rows"],0)

    def test_missing_due_date_is_insufficient(self):
        inv,pay=self.inputs()
        result=analyse_supplier_cashflow(inv.drop(columns="due_date"),pay)
        self.assertEqual(result["status"],"insufficient_data")
        self.assertIn("due_date",result["missing_fields"])

    def test_formatter_avoids_claiming_cash_forecast(self):
        inv,pay=self.inputs()
        output=format_supplier_cashflow(analyse_supplier_cashflow(inv,pay,as_of_date="2026-01-18")).casefold()
        self.assertIn("not a bank balance, cash forecast",output)
        self.assertIn("no foreign-exchange conversion",output)


if __name__=="__main__":
    unittest.main()
