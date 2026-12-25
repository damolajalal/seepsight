import unittest
import pandas as pd
from seepsight.demand_aggregation import aggregate_requisition_demand, format_requisition_demand


class DemandAggregationTests(unittest.TestCase):
    def data(self):
        return pd.DataFrame([
            {"requisition_id":"R1","requisition_line_id":"L1","request_date":"2026-12-01","item_id":"RICE","item":"Rice","requested_qty":10,"unit_of_measure":"bag","location":"Lagos","currency":"NGN"},
            {"requisition_id":"R2","requisition_line_id":"L2","request_date":"2026-12-03","item_id":"RICE","item":"Rice","requested_qty":15,"unit_of_measure":"bag","location":"Lagos","currency":"NGN"},
            {"requisition_id":"R3","requisition_line_id":"L3","request_date":"2026-12-03","item_id":"RICE","item":"Rice","requested_qty":2,"unit_of_measure":"kg","location":"Lagos","currency":"NGN"},
            {"requisition_id":"R4","requisition_line_id":"L4","request_date":"2026-12-03","item_id":"BEANS","item":"Beans","requested_qty":5,"unit_of_measure":"bag","location":"Lagos","currency":"NGN"},
            {"requisition_id":"R5","requisition_line_id":"L5","request_date":"2026-12-03","item_id":"RICE","item":"Rice","requested_qty":7,"unit_of_measure":"bag","location":"Abuja","currency":"NGN"},
        ])

    def test_aggregates_exact_comparable_requisition_lines(self):
        result=aggregate_requisition_demand(self.data())
        frame=result["aggregates"]
        rice=frame[(frame.item_id=="RICE")&(frame.unit_of_measure=="bag")&(frame.location=="Lagos")].iloc[0]
        self.assertEqual(rice.requested_quantity,25)
        self.assertEqual(rice.requisition_count,2)
        self.assertEqual(set(rice.requisition_ids),{"R1","R2"})

    def test_never_combines_items_units_locations_or_currency(self):
        result=aggregate_requisition_demand(self.data())
        self.assertEqual(len(result["aggregates"]),4)
        data=self.data()
        data.loc[1,"currency"]="USD"
        result=aggregate_requisition_demand(data)
        self.assertEqual(len(result["aggregates"]),5)

    def test_invalid_rows_remain_unresolved_not_zero(self):
        data=self.data()
        data.loc[0,"requested_qty"]=None
        data.loc[1,"request_date"]="not-a-date"
        result=aggregate_requisition_demand(data)
        self.assertEqual(result["unresolved_rows"],2)

    def test_missing_required_fields_is_insufficient_data(self):
        result=aggregate_requisition_demand(self.data().drop(columns=["unit_of_measure"]))
        self.assertEqual(result["status"],"insufficient_data")
        self.assertEqual(result["aggregates"].empty,True)

    def test_duplicate_line_ids_are_excluded_as_ambiguous(self):
        data=self.data()
        data.loc[1,"requisition_line_id"]="L1"
        result=aggregate_requisition_demand(data)
        self.assertEqual(result["unresolved_rows"],2)
        self.assertEqual(result["aggregates"]["requested_quantity"].sum(),14)

    def test_weekly_aggregation_uses_week_start_and_rejects_other_periods(self):
        result=aggregate_requisition_demand(self.data(),period="Weekly")
        self.assertTrue(result["aggregates"]["period"].str.startswith("2026-11-30").all())
        with self.assertRaises(ValueError):
            aggregate_requisition_demand(self.data(),period="Yearly")

    def test_formatter_does_not_claim_savings_or_forecast(self):
        output=format_requisition_demand(aggregate_requisition_demand(self.data()))
        self.assertIn("Recorded requisition demand",output)
        self.assertIn("not a forecast",output)


if __name__=="__main__":
    unittest.main()
