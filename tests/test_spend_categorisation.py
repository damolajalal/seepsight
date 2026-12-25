import unittest
import pandas as pd
from seepsight.spend_categorisation import categorise_spend, format_spend_categories


class SpendCategorisationTests(unittest.TestCase):
    def data(self):
        return pd.DataFrame([
            {"po_id":"PO-1","supplier":"A","product":"Laptop computer","po_total_amount":1000,"currency":"NGN"},
            {"po_id":"PO-2","supplier":"B","product":"Office paper and stationery","po_total_amount":200,"currency":"NGN"},
            {"po_id":"PO-3","supplier":"C","product":"Unusual multi-purpose service","po_total_amount":300,"currency":"NGN"},
            {"po_id":"PO-4","supplier":"D","product":"Diesel fuel","po_total_amount":500,"currency":"USD"},
            {"po_id":"PO-5","supplier":"E","product":"Rice","category":"Food procurement","po_total_amount":400,"currency":"NGN"},
        ])

    def test_suggests_categories_from_single_clear_keyword_family(self):
        result=categorise_spend(self.data())
        rows=result["rows"].set_index("po_id")
        self.assertEqual(rows.loc["PO-1","category"],"IT & technology")
        self.assertEqual(rows.loc["PO-1","category_source"],"keyword_suggestion")
        self.assertEqual(rows.loc["PO-5","category"],"Food procurement")
        self.assertEqual(rows.loc["PO-5","category_source"],"source")

    def test_ambiguous_and_unmatched_descriptions_remain_uncategorised(self):
        data=self.data()
        data.loc[2,"product"]="diesel and laptop equipment"
        result=categorise_spend(data)
        row=result["rows"].set_index("po_id").loc["PO-3"]
        self.assertEqual(row["category"],"Uncategorised")
        self.assertEqual(row["review_status"],"Needs review — multiple categories")

    def test_currency_values_are_not_combined(self):
        result=categorise_spend(self.data())
        summary=result["summary"]
        self.assertEqual(set(summary["currency"]),{"NGN","USD"})
        self.assertEqual(summary[summary.currency=="NGN"]["recorded_order_value"].sum(),1900)
        self.assertEqual(summary[summary.currency=="USD"]["recorded_order_value"].sum(),500)

    def test_missing_amount_does_not_become_zero_value(self):
        data=self.data()
        data.loc[0,"po_total_amount"]=None
        result=categorise_spend(data)
        self.assertEqual(result["summary"]["recorded_order_value"].sum(),1400)
        self.assertTrue(result["rows"].loc[result["rows"].po_id=="PO-1","amount"].isna().all())

    def test_missing_po_ids_are_unresolved(self):
        data=self.data()
        data.loc[0,"po_id"]=None
        result=categorise_spend(data)
        self.assertEqual(len(result["rows"]),4)
        self.assertGreaterEqual(result["unresolved_rows"],1)

    def test_requires_stable_order_identifier(self):
        result=categorise_spend(self.data().drop(columns=["po_id"]))
        self.assertEqual(result["status"],"insufficient_data")
        self.assertEqual(len(result["rows"]),0)

    def test_formatter_explains_review_and_currency_limits(self):
        output=format_spend_categories(categorise_spend(self.data()))
        self.assertIn("Spend categorisation review",output)
        self.assertIn("suggestions requiring confirmation",output)
        self.assertIn("never converted or combined",output)


if __name__=="__main__":
    unittest.main()
