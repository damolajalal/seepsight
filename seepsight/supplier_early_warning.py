"""Supplier early-warning trends from observed monthly performance evidence."""
import pandas as pd


SIGNALS = (
    (("late_rate", "late_delivery_rate"), "Late-delivery rate", False),
    (("defect_rate", "defective_rate", "defect_unit_rate"), "Defect rate", False),
    (("non_compliance_rate", "compliance_failure_rate", "noncompliance_rate"), "Compliance-failure rate", False),
    (("approval_delay_rate",), "Approval-delay rate", False),
    (("shortfall_rate", "short_rate"), "Shortfall rate", False),
    (("fill_rate", "delivery_fill_rate"), "Unfilled-quantity rate", True),
    (("compliance_rate",), "Compliance-failure rate", True),
)


def analyse_supplier_early_warnings(supplier_month, min_months=6, material_change=0.02):
    """Compare first/last three distinct observed months; return auditable signals.

    Duplicate rows within a supplier-month are combined using positive order
    counts as weights. Without usable weights, the month is not inferred from
    duplicate rows. Rates outside [0, 1] are rejected. A 2 percentage-point
    change is the default screening threshold, not a statistical significance test.
    """
    if not isinstance(supplier_month, pd.DataFrame):
        raise TypeError("supplier_month must be a pandas DataFrame.")
    required = {"supplier", "po_month"}
    missing = sorted(required - set(supplier_month.columns))
    if missing:
        return {"status": "insufficient_data", "missing_fields": missing,
                "signals": pd.DataFrame(), "message": "Supplier early-warning analysis needs supplier names and dated monthly records."}
    if supplier_month.empty:
        return {"status": "insufficient_data", "missing_fields": [],
                "signals": pd.DataFrame(), "message": "No supplier-month records are available for early-warning analysis."}

    frame = supplier_month.copy()
    frame["_supplier"] = frame["supplier"].astype("string").str.strip()
    frame["_period"] = pd.to_datetime(frame["po_month"], errors="coerce").dt.to_period("M")
    frame = frame[frame["_supplier"].notna() & frame["_supplier"].ne("") & frame["_period"].notna()].copy()
    order_col = next((c for c in ("orders", "order_count", "po_count") if c in frame.columns), None)
    if order_col:
        frame["_weight"] = pd.to_numeric(frame[order_col], errors="coerce")
        frame.loc[~frame["_weight"].gt(0), "_weight"] = float("nan")
    else:
        frame["_weight"] = float("nan")

    rows = []
    for supplier, group in frame.groupby("_supplier", sort=True):
        for aliases, label, invert in SIGNALS:
            metric = next((c for c in aliases if c in group.columns), None)
            if not metric:
                continue
            values = pd.to_numeric(group[metric], errors="coerce")
            valid = values.between(0, 1, inclusive="both") & values.notna()
            selected = group.loc[valid].copy()
            selected["_value"] = values.loc[valid]
            if selected.empty:
                continue
            monthly = []
            for period, month_rows in selected.groupby("_period", sort=True):
                weights = month_rows["_weight"]
                if len(month_rows) > 1 and not weights.notna().all():
                    continue
                if weights.notna().all() and weights.sum() > 0:
                    value = float((month_rows["_value"] * weights).sum() / weights.sum())
                    denominator = float(weights.sum())
                elif len(month_rows) == 1:
                    value = float(month_rows["_value"].iloc[0])
                    denominator = None
                else:
                    continue
                monthly.append((period, value, denominator))
            if len(monthly) < min_months:
                continue
            early, recent = monthly[:3], monthly[-3:]
            def average(window):
                weights = [item[2] for item in window]
                if all(weight is not None and weight > 0 for weight in weights):
                    return sum(item[1] * item[2] for item in window) / sum(weights)
                return sum(item[1] for item in window) / len(window)
            early_value, recent_value = average(early), average(recent)
            if invert:
                early_value, recent_value = 1 - early_value, 1 - recent_value
            delta = recent_value - early_value
            if abs(delta) < material_change:
                direction = "No material change"
            else:
                direction = "Worsened" if delta > 0 else "Improved"
            rows.append({
                "Supplier": str(supplier), "Performance measure": label,
                "Early-period average": early_value,
                "Recent-period average": recent_value,
                "Change (percentage points)": delta * 100,
                "Direction": direction,
                "Early window": f"{early[0][0]} to {early[-1][0]}",
                "Recent window": f"{recent[0][0]} to {recent[-1][0]}",
                "Early orders": sum(item[2] or 0 for item in early),
                "Recent orders": sum(item[2] or 0 for item in recent),
                "Months compared": len(monthly),
            })
    signals = pd.DataFrame(rows)
    if signals.empty:
        message = (
            f"Supplier early-warning analysis needs at least six dated monthly observations (minimum {min_months} distinct valid monthly observations) "
            "for each measure and supplier. Duplicate months are combined only when order weights are usable; "
            "missing or out-of-range rates are excluded, not treated as zero."
        )
        return {"status": "insufficient_data", "missing_fields": [], "signals": signals, "message": message}
    signals = signals.sort_values(
        ["Direction", "Change (percentage points)"],
        ascending=[True, False], kind="stable"
    ).reset_index(drop=True)
    worsening = signals[signals["Direction"] == "Worsened"]
    if worsening.empty:
        message = (
            "No material deterioration was measured in the available supplier performance signals. "
            "This is not proof that suppliers are risk-free; missing measures and periods are excluded."
        )
    else:
        worst = worsening.iloc[0]
        message = (
            f"{worsening['Supplier'].nunique()} supplier(s) show at least one worsening measured signal. "
            f"The largest observed change is {worst['Performance measure'].lower()} for {worst['Supplier']}, "
            f"up {worst['Change (percentage points)']:.1f} percentage points from "
            f"{worst['Early window']} to {worst['Recent window']}. "
            "This is an evidence-based screening alert, not a causal finding or composite supplier rating."
        )
    return {"status": "success", "missing_fields": [], "signals": signals, "message": message}
