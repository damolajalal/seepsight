import unittest
import pandas as pd

from seepsight.supplier_risk_profile import analyse_supplier_risk_profile, format_supplier_risk_profile


def _history(months=6):
    return pd.DataFrame([
        {"supplier": "Alpha", "po_month": f"2026-{m:02d}", "orders": 10,
         "late_rate": 0.05 if m <= 3 else 0.20, "defect_rate": 0.01}
        for m in range(1, months + 1)
    ])


def _orders():
    return pd.DataFrame([
        {"po_id": "P1", "supplier_id": "A", "supplier": "Alpha", "currency": "NGN", "po_total_amount": 700},
        {"po_id": "P2", "supplier_id": "A", "supplier": "Alpha", "currency": "NGN", "po_total_amount": 300},
        {"po_id": "P3", "supplier_id": "B", "supplier": "Beta", "currency": "NGN", "po_total_amount": 500},
    ])


class SupplierRiskProfileTests(unittest.TestCase):
    def test_profile_keeps_performance_and_concentration_indicators_separate(self):
        result = analyse_supplier_risk_profile(_orders(), _history())
        assert result["status"] == "success"
        alpha = result["profiles"].set_index("Supplier").loc["Alpha"]
        assert alpha["Observed months"] == 6
        assert alpha["Latest late-delivery rate"] == 0.20
        assert alpha["Worsening signals"] >= 1
        assert alpha["Spend share (NGN)"] == 2 / 3
        assert "Risk score" not in result["profiles"].columns


    def test_missing_history_is_not_reported_as_zero_or_safe(self):
        result = analyse_supplier_risk_profile(_orders(), pd.DataFrame())
        assert result["status"] == "success"
        alpha = result["profiles"].set_index("Supplier").loc["Alpha"]
        assert pd.isna(alpha.get("Observed months"))
        assert pd.isna(alpha.get("Latest late-delivery rate"))
        assert "Missing measures" in " ".join(result["limitations"])


    def test_invalid_rates_are_excluded_not_clipped(self):
        history = _history()
        history.loc[5, "late_rate"] = 1.5
        result = analyse_supplier_risk_profile(None, history)
        alpha = result["profiles"].iloc[0]
        assert alpha["Latest late-delivery rate"] == 0.20
        assert alpha["late-delivery rate evidence month"] == "2026-05"


    def test_insufficient_inputs_return_inconclusive_result(self):
        result = analyse_supplier_risk_profile(None, None)
        assert result["status"] == "insufficient_data"
        assert result["profiles"].empty


    def test_formatter_explains_no_composite_score_and_evidence_limits(self):
        result = analyse_supplier_risk_profile(_orders(), _history())
        output = format_supplier_risk_profile(result).casefold()
        assert "does not calculate a composite risk score" in output
        assert "missing measures" in output
