import pandas as pd

from seepsight.global_agent import _intelligence_readiness_context


def test_readiness_context_uses_company_tables_and_returns_breakdown():
    workspace = {
        "company_id": "company-123",
        "supplemental_tables": {
            "purchase_orders": pd.DataFrame([
                {"po_id": "PO1", "supplier_id": "S1", "po_date": "2026-01-01",
                 "quantity": 5, "unit_price": 12},
            ])
        },
    }
    answer = _intelligence_readiness_context(
        workspace, "Show procurement intelligence readiness"
    )
    assert "Procurement intelligence data-readiness score" in answer
    assert "Purchase orders: 100.0/100" in answer
    assert "Suppliers: Not assessed" in answer


def test_readiness_context_does_not_use_shared_demo_data():
    answer = _intelligence_readiness_context(
        {"demo_mode": True, "company_id": "demo", "purchase_orders": pd.DataFrame([{"po_id": "PO1"}])},
        "Show procurement intelligence readiness",
    )
    assert "shared demo records are not used" in answer
    assert "100.0/100" not in answer


def test_readiness_context_requires_confirmed_company_workspace():
    answer = _intelligence_readiness_context(
        {"purchase_orders": pd.DataFrame([{"po_id": "PO1"}])},
        "Show procurement intelligence readiness",
    )
    assert "company workspace could not be confirmed" in answer
