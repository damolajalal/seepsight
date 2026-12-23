import pandas as pd
from unittest import TestCase

from seepsight.reorder_planner import build_reorder_plan


def test_reorder_plan_calculates_reorder_point_and_target_quantity():
    inventory = pd.DataFrame([{
        "product_id": "MAIZE", "stock_on_hand": 100,
        "average_daily_usage": 5, "lead_time_days": 10,
        "safety_stock": 20, "unit_of_measure": "bag",
    }])
    plan = build_reorder_plan(inventory, target_coverage_days=30)[0]
    assert plan["reorder_point"] == 70
    assert plan["recommended_order_qty"] == 70
    assert plan["status"] == "healthy"


def test_reorder_plan_flags_stock_below_reorder_point():
    inventory = pd.DataFrame([{
        "product_id": "RICE", "stock_on_hand": 40,
        "average_daily_usage": 5, "lead_time_days": 10,
        "safety_stock": 20,
    }])
    plan = build_reorder_plan(inventory)[0]
    assert plan["reorder_point"] == 70
    assert plan["recommended_order_qty"] == 110
    assert plan["status"] == "reorder"


def test_reorder_plan_derives_daily_usage_only_with_explicit_period():
    inventory = pd.DataFrame([{
        "sku": "SOAP", "stock_on_hand": 10, "quantity_issued": 60,
        "usage_period_days": 30, "lead_time_days": 5, "safety_stock": 5,
    }])
    plan = build_reorder_plan(inventory)[0]
    assert plan["average_daily_usage"] == 2
    assert plan["reorder_point"] == 15
    assert plan["status"] == "reorder"


def test_reorder_plan_uses_supplied_reorder_level_but_does_not_invent_order_qty():
    inventory = pd.DataFrame([{
        "product_id": "FLOUR", "stock_on_hand": 4, "reorder_level": 8,
    }])
    plan = build_reorder_plan(inventory)[0]
    assert plan["reorder_point"] == 8
    assert plan["status"] == "reorder"
    assert plan["recommended_order_qty"] is None


def test_reorder_plan_does_not_infer_usage_period_or_lead_time():
    inventory = pd.DataFrame([{
        "product_id": "SUGAR", "stock_on_hand": 3, "quantity_issued": 90,
    }])
    plan = build_reorder_plan(inventory)[0]
    assert plan["status"] == "insufficient_data"
    assert plan["recommended_order_qty"] is None


def test_reorder_plan_rejects_invalid_target_coverage():
    with TestCase().assertRaisesRegex(ValueError, "target_coverage_days"):
        build_reorder_plan(pd.DataFrame([{"stock_on_hand": 1}]), 0)
