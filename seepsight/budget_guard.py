"""Evidence-led budget guard for approved procurement commitments."""
import pandas as pd
from seepsight.control_detectors import detect_purchase_commitments_over_budget


def assess_budget_guard(orders, budgets):
    if not isinstance(orders,pd.DataFrame) or not isinstance(budgets,pd.DataFrame):
        raise TypeError("orders and budgets must be DataFrames.")
    required_orders={"po_date","currency"}
    required_budgets={"budget_amount","period_start","period_end","budget_status","currency"}
    missing_orders=sorted(required_orders-set(orders.columns))
    missing_budgets=sorted(required_budgets-set(budgets.columns))
    if "po_total_amount" not in orders and not {"ordered_qty","po_unit_price"}.issubset(orders.columns):
        missing_orders.extend(sorted({"ordered_qty","po_unit_price"}-set(orders.columns)))
    if orders.empty or budgets.empty or missing_orders or missing_budgets:
        return {"status":"insufficient_data","findings":pd.DataFrame(),"coverage":{
            "order_rows":len(orders),"budget_rows":len(budgets),
            "missing_order_fields":missing_orders,"missing_budget_fields":missing_budgets},
            "limitations":["Budget monitoring requires dated purchase commitments and explicitly approved budgets with comparable currency and period fields."]}
    findings=detect_purchase_commitments_over_budget(orders,budgets)
    return {"status":"review_required" if not findings.empty else "no_overrun_detected",
            "findings":findings,"coverage":{"order_rows":len(orders),"budget_rows":len(budgets),
            "missing_order_fields":[],"missing_budget_fields":[]},
            "limitations":[
                "This compares purchase-order commitments with approved budget periods; it does not measure invoices paid or cash expenditure.",
                "Where PO totals are unavailable, commitment is estimated as ordered quantity multiplied by PO unit price.",
                "Only explicitly approved/active/authorised budgets are considered.",
                "Currency is matched exactly; no foreign-exchange conversion is performed.",
                "Ambiguous overlapping budget scopes and duplicate PO identifiers are excluded from findings.",
                "No overrun detected does not prove all budgets or commitments are complete.",
                "An overrun is a control exception for review, not proof of unauthorised spending or financial loss.",
            ]}


def format_budget_guard(result):
    if not isinstance(result,dict): return "Budget monitoring is unavailable."
    coverage=result.get("coverage") or {}
    if result.get("status")=="insufficient_data":
        missing=[]
        if coverage.get("missing_order_fields"): missing.append("purchase-order fields: "+", ".join(coverage["missing_order_fields"]))
        if coverage.get("missing_budget_fields"): missing.append("budget fields: "+", ".join(coverage["missing_budget_fields"]))
        detail=" Missing "+ "; ".join(missing)+"." if missing else ""
        return "Budget monitoring is inconclusive: required source data is missing or empty."+detail
    findings=result.get("findings")
    count=len(findings) if isinstance(findings,pd.DataFrame) else 0
    if count==0:
        lines=["No budget overruns were detected in the supplied, comparable records."]
    else:
        lines=[f"## Budget Guard — {count} budget overrun(s) require review"]
        for _,row in findings.iterrows():
            lines.append(
                f"- Budget {row['budget_id'] or 'not identified'} ({row['currency']}, "
                f"{pd.Timestamp(row['period_start']).date()} to {pd.Timestamp(row['period_end']).date()}): "
                f"approved {row['budget_amount']:,.2f}; committed {row['committed_amount']:,.2f}; "
                f"overrun {row['overrun_amount']:,.2f}. Basis: {row['commitment_basis']}. "
                f"Evidence: {row['evidence']}"
            )
    lines.extend("- "+item for item in result.get("limitations",[]))
    return "\n".join(lines)
