"""Evidence-grounded supplier profiles with separate, auditable indicators."""
import pandas as pd

from seepsight import supplier_dependency, supplier_early_warning


RATE_GROUPS = (
    (("late_rate", "late_delivery_rate"), "Latest late-delivery rate"),
    (("defect_rate", "defective_rate", "defect_unit_rate"), "Latest defect rate"),
    (("non_compliance_rate", "compliance_failure_rate", "noncompliance_rate"), "Latest compliance-failure rate"),
    (("approval_delay_rate",), "Latest approval-delay rate"),
    (("shortfall_rate", "short_rate"), "Latest shortfall rate"),
    (("fill_rate", "delivery_fill_rate"), "Latest fill rate"),
)


def _valid_rate(series):
    values = pd.to_numeric(series, errors="coerce")
    return values.where(values.between(0, 1, inclusive="both"))


def analyse_supplier_risk_profile(orders=None, supplier_month=None):
    """Build a profile without a composite score or treating missing evidence as safe."""
    if orders is not None and not isinstance(orders, pd.DataFrame):
        raise TypeError("orders must be a pandas DataFrame or None.")
    if supplier_month is not None and not isinstance(supplier_month, pd.DataFrame):
        raise TypeError("supplier_month must be a pandas DataFrame or None.")
    orders = orders if isinstance(orders, pd.DataFrame) else pd.DataFrame()
    history = supplier_month if isinstance(supplier_month, pd.DataFrame) else pd.DataFrame()
    if orders.empty and history.empty:
        return {"status": "insufficient_data", "profiles": pd.DataFrame(),
                "message": "Supplier risk profiles need company purchase-order or supplier-month evidence.",
                "limitations": ["No composite risk score is calculated."]}

    profiles = {}
    def entry(name):
        key = str(name).strip().casefold()
        if not key:
            return None
        if key not in profiles:
            profiles[key] = {"Supplier": str(name).strip()}
        return profiles[key]

    history_supplier = next((c for c in ("supplier", "supplier_name", "vendor") if c in history.columns), None)
    period_col = next((c for c in ("po_month", "month", "period", "date") if c in history.columns), None)
    if history_supplier and period_col and not history.empty:
        frame = history.copy()
        frame["_supplier_key"] = frame[history_supplier].astype("string").str.strip()
        frame["_period"] = pd.to_datetime(frame[period_col], errors="coerce").dt.to_period("M")
        frame = frame[frame["_supplier_key"].notna() & frame["_supplier_key"].ne("") & frame["_period"].notna()].copy()
        for name, group in frame.groupby("_supplier_key", sort=True):
            row = entry(name)
            if row is None:
                continue
            row["Observed months"] = int(group["_period"].nunique())
            row["Latest observed month"] = str(group["_period"].max())
            row["History source rows"] = int(len(group))
            for aliases, label in RATE_GROUPS:
                metric = next((c for c in aliases if c in group.columns), None)
                if not metric:
                    continue
                values = _valid_rate(group[metric])
                valid = values.notna()
                if valid.any():
                    latest_period = group.loc[valid, "_period"].max()
                    latest_values = values.loc[valid & group["_period"].eq(latest_period)]
                    if len(latest_values):
                        row[label] = float(latest_values.mean())
                        row[label.replace("Latest ", "") + " evidence month"] = str(latest_period)
            warning = supplier_early_warning.analyse_supplier_early_warnings(group)
            if warning.get("status") == "success":
                signals = warning["signals"]
                row["Worsening signals"] = int((signals["Direction"] == "Worsened").sum())
                row["Improving signals"] = int((signals["Direction"] == "Improved").sum())
                row["Early-warning coverage"] = int(signals["Performance measure"].nunique())
            else:
                row["Worsening signals"] = None
                row["Improving signals"] = None
                row["Early-warning coverage"] = 0

    concentration = supplier_dependency.analyse_supplier_dependency(orders) if not orders.empty else None
    if concentration and concentration.get("status") == "success":
        shares = concentration["supplier_shares"]
        for _, item in shares.iterrows():
            row = entry(item["supplier"])
            if row is not None:
                row[f"Spend share ({item['currency']})"] = float(item["spend_share"])
                row[f"POs ({item['currency']})"] = int(item["po_count"])
                row[f"Recorded spend ({item['currency']})"] = float(item["recorded_spend"])
                row["Supplier ID"] = str(item["supplier_id"])

    result = pd.DataFrame(list(profiles.values()))
    if result.empty:
        return {"status": "insufficient_data", "profiles": result,
                "message": "No supplier could be identified from the supplied evidence.",
                "limitations": ["Supplier identifiers and source records were insufficient."]}
    result = result.sort_values("Supplier", kind="stable").reset_index(drop=True)
    available = [c for c in result.columns if c.startswith("Spend share (")]
    result["Evidence domains"] = result.apply(
        lambda row: sum(pd.notna(row.get(c)) for c in (
            "Observed months", "Latest late-delivery rate", "Latest defect rate",
            "Latest compliance-failure rate", "Worsening signals"
        )) + sum(pd.notna(row.get(c)) for c in available), axis=1
    )
    limitations = [
        "This profile presents separate indicators; it does not calculate a composite risk score or declare a supplier safe or unsafe.",
        "Missing measures and months are unavailable evidence, not zero incidents or good performance.",
        "Monthly rates are shown only for the latest valid observed month; invalid rates outside 0–1 are excluded.",
        "Early-warning comparisons require at least six distinct valid monthly observations for each measure.",
        "Spend concentration is currency-specific and reflects only unique, valid PO records; no exchange-rate conversion is performed.",
        "Performance indicators do not establish cause, future failure, supplier criticality or replacement availability."
    ]
    return {"status": "success", "profiles": result, "supplier_count": int(len(result)),
            "concentration_status": concentration.get("status") if concentration else "not_assessed",
            "concentration_summary": concentration.get("currency_summary") if concentration and concentration.get("status") == "success" else pd.DataFrame(),
            "limitations": limitations,
            "message": f"Built evidence profiles for {len(result)} supplier(s). Indicators remain separate; missing evidence is not treated as good performance."}


def format_supplier_risk_profile(result):
    if not isinstance(result, dict) or result.get("status") != "success":
        return (result or {}).get("message", "Supplier risk profile is inconclusive.")
    lines = ["## Supplier risk profiles", result.get("message", "")]
    profiles = result.get("profiles")
    if isinstance(profiles, pd.DataFrame) and not profiles.empty:
        for _, row in profiles.iterrows():
            parts = []
            for column in profiles.columns:
                if column.startswith("Latest ") and pd.notna(row.get(column)):
                    try:
                        numeric_rate = float(row[column])
                    except (TypeError, ValueError):
                        continue
                    parts.append(f"{column.removeprefix('Latest ')}: {numeric_rate:.1%}")
            months = row.get("Observed months")
            if pd.notna(months):
                parts.append(f"{int(months)} observed months")
            worsening = row.get("Worsening signals")
            if pd.notna(worsening):
                parts.append(f"{int(worsening)} worsening signals")
            for column in profiles.columns:
                if column.startswith("Spend share (") and pd.notna(row.get(column)):
                    parts.append(f"{column}: {float(row[column]):.1%}")
            lines.append(f"- **{row['Supplier']}** — " + ("; ".join(parts) if parts else "limited evidence available"))
    lines.extend("- " + item for item in result.get("limitations", []))
    return "\n".join(lines)
