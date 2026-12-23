"""Source-file reader tests for preserving original procurement values."""

import json
import os
import tempfile
import unittest
from decimal import Decimal

from seepsight import engine


class SourceValuePreservationTests(unittest.TestCase):
    def _write_temp(self, suffix, content):
        handle = tempfile.NamedTemporaryFile(
            mode="w", suffix=suffix, encoding="utf-8", delete=False
        )
        handle.write(content)
        handle.close()
        self.addCleanup(lambda: os.path.exists(handle.name) and os.unlink(handle.name))
        return handle.name

    def test_csv_reader_preserves_leading_zeroes_and_decimal_text(self):
        path = self._write_temp(
            ".csv",
            "PO Number,Amount\n0000123,12345678901234567890.123456789\n",
        )
        frame = engine.read_any(path)
        self.assertEqual(frame.iloc[0]["PO Number"], "0000123")
        self.assertEqual(frame.iloc[0]["Amount"], "12345678901234567890.123456789")

    def test_json_reader_preserves_high_precision_decimal_values(self):
        path = self._write_temp(
            ".json",
            '[{"po_id":"PO-1","amount":12345678901234567890.123456789}]',
        )
        frame = engine.read_any(path)
        self.assertEqual(
            frame.iloc[0]["amount"],
            Decimal("12345678901234567890.123456789"),
        )


    def test_invalid_required_transaction_values_are_counted_and_explained(self):
        import pandas as pd

        source = pd.DataFrame([
            {
                "po_id": "PO-VALID", "supplier": "Alpha", "po_date": "2026-01-01",
                "ordered_qty": "10", "po_unit_price": "25",
            },
            {
                "po_id": "PO-BAD-DATE", "supplier": "Alpha", "po_date": "not-a-date",
                "ordered_qty": "10", "po_unit_price": "25",
            },
            {
                "po_id": "PO-BAD-QTY", "supplier": "Alpha", "po_date": "2026-01-02",
                "ordered_qty": "not-a-quantity", "po_unit_price": "25",
            },
            {
                "po_id": "PO-NO-PRICE", "supplier": "Alpha", "po_date": "2026-01-03",
                "ordered_qty": "10", "po_unit_price": None,
            },
        ])

        result = engine.onboard(df=source, verbose=False, with_ml=False)

        self.assertEqual(len(result["ledger"]), 1)
        dropped = result["quality"]["dropped"]
        self.assertEqual(dropped["rows_without_valid_po_date"], 1)
        self.assertEqual(dropped["rows_without_valid_ordered_quantity"], 1)
        self.assertEqual(dropped["rows_excluded_missing_required_transaction_fields"], 2)
        self.assertEqual(dropped["rows_without_valid_order_value"], 1)
        warnings = " ".join(result["quality"]["warnings"])
        self.assertIn("2 rows were excluded", warnings)
        self.assertIn("1 row was excluded", warnings)


    def test_numeric_parser_handles_common_locale_formats_and_negative_amounts(self):
        cases = {
            "1,234.56": 1234.56,
            "1.234,56": 1234.56,
            "1,25": 1.25,
            "(125.50)": -125.50,
            "-75.25": -75.25,
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                self.assertAlmostEqual(engine.to_number(source), expected, places=6)

    def test_date_parser_handles_unambiguous_day_first_and_month_first_values(self):
        import pandas as pd

        values = pd.Series(["31/12/2026", "12/31/2026", "2026-12-22"])
        parsed = engine.to_dates(values)
        self.assertEqual(parsed.iloc[0], pd.Timestamp("2026-12-31"))
        self.assertEqual(parsed.iloc[1], pd.Timestamp("2026-12-31"))
        self.assertEqual(parsed.iloc[2], pd.Timestamp("2026-12-22"))


    def test_ambiguous_date_format_can_be_selected_explicitly(self):
        import pandas as pd

        source = pd.Series(["03/04/2026"])
        dmy = engine.to_dates(source, date_format="DMY")
        mdy = engine.to_dates(source, date_format="MDY")
        self.assertEqual(dmy.iloc[0], pd.Timestamp("2026-04-03"))
        self.assertEqual(mdy.iloc[0], pd.Timestamp("2026-03-04"))
        self.assertEqual(engine.ambiguous_numeric_date_count(source), 1)

    def test_auto_date_format_warns_when_source_dates_are_ambiguous(self):
        import pandas as pd

        source = pd.DataFrame([
            {"po_id": "PO-1", "supplier": "Alpha", "po_date": "03/04/2026",
             "ordered_qty": "2", "po_unit_price": "10"},
        ])
        result = engine.onboard(df=source, verbose=False, with_ml=False)
        warning_text = " ".join(result["quality"]["warnings"])
        self.assertIn("Ambiguous numeric dates", warning_text)
        self.assertIn("po_date: 1", warning_text)

    def test_explicit_mdy_format_suppresses_ambiguity_warning(self):
        import pandas as pd

        source = pd.DataFrame([
            {"po_id": "PO-1", "supplier": "Alpha", "po_date": "03/04/2026",
             "ordered_qty": "2", "po_unit_price": "10"},
        ])
        result = engine.onboard(
            df=source, config={"date_format": "MDY"}, verbose=False, with_ml=False
        )
        warning_text = " ".join(result["quality"]["warnings"])
        self.assertNotIn("Ambiguous numeric dates", warning_text)
        self.assertEqual(result["ledger"].iloc[0]["po_date"], pd.Timestamp("2026-03-04"))


    def test_multi_table_onboarding_honours_explicit_date_format(self):
        import pandas as pd

        orders = pd.DataFrame([
            {"po_id": "PO-1", "supplier": "Alpha", "po_date": "03/04/2026",
             "ordered_qty": "2", "po_unit_price": "10"},
        ])
        dmy = engine.onboard_tables(
            {"orders": orders}, config={"date_format": "DMY"}, verbose=False, with_ml=False
        )
        mdy = engine.onboard_tables(
            {"orders": orders}, config={"date_format": "MDY"}, verbose=False, with_ml=False
        )
        self.assertEqual(dmy["ledger"].iloc[0]["po_date"], pd.Timestamp("2026-04-03"))
        self.assertEqual(mdy["ledger"].iloc[0]["po_date"], pd.Timestamp("2026-03-04"))
        self.assertFalse(any("may mean either" in w for w in mdy["quality"]["warnings"]))


    def test_inventory_onboarding_retains_replenishment_planning_fields(self):
        import pandas as pd

        orders = pd.DataFrame([{
            "po_id": "PO-1", "supplier": "Alpha", "po_date": "2026-12-01",
            "ordered_qty": 10, "po_unit_price": 20,
        }])
        inventory = pd.DataFrame([{
            "inventory_id": "INV-1", "product_id": "ITEM-1",
            "stock_on_hand": 40, "unit_of_measure": "bag", "quantity_issued": 60,
            "usage_period_days": 30, "lead_time_days": 5,
            "safety_stock": 10, "reorder_level": 20,
        }])
        result = engine.onboard_tables(
            {"orders": orders, "inventory": inventory},
            verbose=False, with_ml=False,
        )
        retained = result["supplemental_tables"]["inventory"]
        self.assertEqual(retained.iloc[0]["stock_on_hand"], 40)
        self.assertEqual(retained.iloc[0]["unit_of_measure"], "bag")
        self.assertEqual(retained.iloc[0]["quantity_issued"], 60)
        self.assertEqual(retained.iloc[0]["usage_period_days"], 30)
        self.assertEqual(retained.iloc[0]["lead_time_days"], 5)
        self.assertEqual(retained.iloc[0]["safety_stock"], 10)


if __name__ == "__main__":
    unittest.main()
