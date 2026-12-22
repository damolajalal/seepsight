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


if __name__ == "__main__":
    unittest.main()
