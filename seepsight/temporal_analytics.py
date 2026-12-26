"""Evidence-grounded temporal, seasonal, supplier and commodity analytics.

All metrics are calculated from the active company's saved analysis tables.
The module never infers a cause (such as scarcity) from correlation alone.
"""
import re

import pandas as pd

from seepsight import supplier_early_warning


def _frame(value):
    return value if isinstance(value, pd.DataFrame) else pd.DataFrame()


def _column(frame, names):
    return next((name for name in names if name in frame.columns), None)


def _number(frame, name):
    if not name or name not in frame:
        return pd.Series(float("nan"), index=frame.index)
    return pd.to_numeric(frame[name], errors="coerce")


def _period(frame, column):
    values = pd.to_datetime(frame[column], errors="coerce")
    return values


def aggregate_time_granularity(frame, granularity="Monthly", period_column=None):
    """Aggregate procurement history into one consistent monthly or yearly axis.

    Monetary/count totals are summed. Rates and averages use quantity/order
    weighted averages where a suitable denominator exists, otherwise a mean.
    Supplier, product, unit, currency, branch and category dimensions are kept
    separate so incompatible records are never blended.
    """
    if not isinstance(frame, pd.DataFrame) or frame.empty:
        return pd.DataFrame()
    mode = str(granularity or "Monthly").strip().casefold()
    if mode not in {"monthly", "yearly"}:
        raise ValueError("granularity must be 'Monthly' or 'Yearly'")
    period_column = period_column or _column(
        frame, ("po_month", "month", "period", "date")
    )
    if not period_column or period_column not in frame.columns:
        return pd.DataFrame()

    data = frame.copy()
    data["_parsed_period"] = pd.to_datetime(data[period_column], errors="coerce")
    data = data.dropna(subset=["_parsed_period"]).copy()
    if data.empty:
        return pd.DataFrame()
    frequency = "M" if mode == "monthly" else "Y"
    data["_time_bucket"] = data["_parsed_period"].dt.to_period(frequency).dt.to_timestamp()

    dimensions = [
        column for column in (
            "supplier", "supplier_name", "vendor", "product", "product_id",
            "sku", "category", "unit_of_measure", "currency", "branch",
            "branch_id", "warehouse",
        )
        if column in data.columns and column != period_column
    ]
    numeric_columns = [
        column for column in data.columns
        if column not in {period_column, "_parsed_period", "_time_bucket", *dimensions}
        and pd.api.types.is_numeric_dtype(data[column])
    ]
    group_keys = dimensions + ["_time_bucket"]
    records = []
    for key, group in data.groupby(group_keys, dropna=False, sort=True):
        key_values = key if isinstance(key, tuple) else (key,)
        record = dict(zip(group_keys, key_values))
        for column in numeric_columns:
            values = pd.to_numeric(group[column], errors="coerce")
            name = str(column).casefold()
            is_average = (
                name.startswith("avg_") or "average" in name
                or name.endswith("_rate") or name == "fill_rate"
                or "unit_price" in name or "volatility" in name
            )
            if is_average:
                weight_column = (
                    "ordered_qty" if any(term in name for term in ("price", "fill", "shortfall"))
                    else "orders"
                )
                weights = (
                    pd.to_numeric(group[weight_column], errors="coerce").clip(lower=0)
                    if weight_column in group.columns
                    else pd.Series(1.0, index=group.index)
                )
                valid = values.notna() & weights.notna() & weights.gt(0)
                record[column] = (
                    float((values[valid] * weights[valid]).sum() / weights[valid].sum())
                    if valid.any() else (float(values.mean()) if values.notna().any() else float("nan"))
                )
            else:
                record[column] = float(values.sum()) if values.notna().any() else float("nan")
        records.append(record)

    result = pd.DataFrame(records)
    if result.empty:
        return result
    result[period_column] = result["_time_bucket"].dt.strftime(
        "%Y-%m" if mode == "monthly" else "%Y"
    )
    result = result.drop(columns=["_time_bucket"])
    return result.sort_values(dimensions + [period_column]).reset_index(drop=True)


def _money(currency, value):
    return f"{currency} {float(value):,.2f}"


def _supplier_name(frame, question):
    names = []
    for column in ("supplier", "supplier_name", "vendor", "entity"):
        if column in frame:
            names.extend(str(v) for v in frame[column].dropna().unique())
    names = sorted(set(names), key=len, reverse=True)
    return next((name for name in names if name.casefold() in question.casefold()), None)


def _requested_supplier(frame, question):
    """Match a saved supplier name, or retain an explicitly named unknown supplier."""
    matched = _supplier_name(frame, question)
    if matched:
        return matched
    explicit = re.search(r"\b(supplier|vendor)\s+([A-Za-z0-9][A-Za-z0-9_-]*)", str(question or ""), re.I)
    if explicit:
        candidate = explicit.group(2)
        stop_words = {"fails", "fail", "failure", "has", "have", "with", "delivery", "deliveries", "late", "short", "seasonal", "performance", "most", "which", "issues", "orders"}
        if candidate.casefold() not in stop_words:
            return explicit.group(1).title() + " " + candidate
    return None


def _metric(question):
    q = question.casefold()
    if any(word in q for word in ("invoice", "overbill", "overprice", "overcharge", "overcharged", "price", "price variance", "price discrepancy")):
        return "price"
    if any(word in q for word in ("short", "shortage", "scarce", "not supply", "fail to supply", "under-deliver", "underdeliver", "fill rate", "quantity")):
        return "shortfall"
    if any(word in q for word in ("fail", "failure")) and "delivery" not in q and "late" not in q and "delay" not in q:
        return "shortfall"
    if any(word in q for word in ("approval", "approver", "sign-off")):
        return "approval"
    if any(word in q for word in ("exposure", "potential cost", "financial impact", "money at risk")):
        return "exposure"
    if any(word in q for word in ("spend", "value", "amount", "cost", "financial", "money")):
        return "spend"
    return "late"


def _monthly_metric(frame, metric, question=""):
    q = str(question or "").casefold()
    if metric == "price":
        if any(word in q for word in ("exposure", "amount", "cost", "value", "money")):
            col = _column(frame, ("price_variance_exposure", "invoice_price_exposure"))
            if col:
                return _number(frame, col), "invoice price-variance exposure", "highest"
        col = _column(frame, ("price_variance_orders", "overpriced_orders"))
        if col:
            return _number(frame, col), "orders with invoice price discrepancies", "highest"
    if metric == "shortfall":
        if any(word in q for word in ("exposure", "amount at risk", "financial impact", "cost", "money")):
            col = _column(frame, ("short_delivery_exposure", "potential_exposure"))
            if col:
                return _number(frame, col), "short-delivery exposure", "highest"
        if any(word in q for word in ("unit", "quantity", "how many units")):
            col = _column(frame, ("short_units", "units_short"))
            if col:
                return _number(frame, col), "short units", "highest"
        if any(word in q for word in ("how many", "count", "number of", "most short", "most shortage")):
            col = _column(frame, ("orders_with_shortage", "shortage_orders"))
            if col:
                return _number(frame, col), "orders with short delivery", "highest"
        col = _column(frame, ("shortfall_rate", "short_rate"))
        if col:
            return _number(frame, col), "shortfall rate", "highest"
        fill = _column(frame, ("fill_rate", "delivery_fill_rate"))
        if fill:
            return 1.0 - _number(frame, fill), "estimated unfilled quantity rate (1 - fill rate)", "highest"
    if metric == "approval":
        if any(word in q for word in ("how many", "count", "number of", "most slow", "most approval")):
            col = _column(frame, ("slow_approval_orders", "approval_delay_orders"))
            if col:
                return _number(frame, col), "orders with slow approvals", "highest"
        if any(word in q for word in ("rate", "share", "percentage")):
            col = _column(frame, ("approval_delay_rate",))
            if col:
                return _number(frame, col), "slow-approval rate", "highest"
        col = _column(frame, ("avg_approval_days", "approval_days"))
        if col:
            return _number(frame, col), "average approval days", "highest"
    if metric == "exposure":
        col = _column(frame, ("potential_exposure", "identified_exposure"))
        if col:
            return _number(frame, col), "potential exposure", "highest"
    if metric == "spend":
        col = _column(frame, ("spend", "total_spend", "po_total", "amount"))
        if col:
            return _number(frame, col), "purchasing spend", "highest"
    if any(word in q for word in ("how many", "count", "number of", "most late", "most delays")):
        col = _column(frame, ("late_orders", "late_delivery_orders"))
        if col:
            return _number(frame, col), "late-delivery orders", "highest"
    col = _column(frame, ("late_rate", "late_delivery_rate"))
    if col:
        return _number(frame, col), "late-delivery rate", "highest"
    col = _column(frame, ("avg_days_late", "days_late"))
    if col:
        return _number(frame, col), "average days late", "highest"
    return None, None, None


def _format_metric(value, label, currency):
    if "rate" in label or "percentage" in label:
        return f"{float(value) * 100:.1f}%"
    if "exposure" in label or "spend" in label:
        return _money(currency, value)
    if "days" in label:
        return f"{float(value):.2f} day(s)"
    if "unit" in label:
        return f"{float(value):,.2f} unit(s)"
    return f"{float(value):,.0f}"


def _recurring_peak_year_counts(frame, entity_col):
    """Count only years where an entity had one unambiguous highest-risk month."""
    data = frame.dropna(subset=[entity_col, "_period", "_metric"]).copy()
    if data.empty:
        return {}
    data["_calendar_month"] = data["_period"].dt.month
    data["_year"] = data["_period"].dt.year
    annual = data.groupby([entity_col, "_year"])["_metric"].max().rename("_annual_max")
    data = data.join(annual, on=[entity_col, "_year"])
    peaks = data.loc[data["_metric"].eq(data["_annual_max"]), [entity_col, "_year", "_calendar_month"]].drop_duplicates()
    unique_peak_years = peaks.groupby([entity_col, "_year"])["_calendar_month"].nunique()
    valid = unique_peak_years[unique_peak_years == 1].index
    peaks = peaks.set_index([entity_col, "_year"]).loc[lambda x: x.index.isin(valid)].reset_index()
    counts = peaks.groupby([entity_col, "_calendar_month"])["_year"].nunique()
    return {(entity, int(month)): int(years) for (entity, month), years in counts.items()}

def answer_question(workspace, question, currency="NGN", finish=None):
    """Answer temporal/seasonal/supplier/commodity questions; return None if out of scope."""
    q = str(question or "").strip()
    lower = q.casefold()
    temporal = any(word in lower for word in (
        "when", "which month", "what month", "which period", "what period",
        "over time", "trend", "season", "seasonal", "month", "quarter",
        "deteriorat", "declin", "worsen", "most risky period", "fail",
        "failure", "supply", "shortage", "underperform", "delivery pattern",
        "regional", "region", "across states", "between states", "which state", "which location",
        "concentration", "concentrated", "dependence", "dependent", "dependency", "reliance", "reliant", "dominant supplier", "top supplier", "supplier share", "single supplier",
        "market price", "market benchmark", "external benchmark", "benchmark price", "reference price",
        "volatility",
    ))
    commodity = any(word in lower for word in ("commodity", "product", "item", "sku", "stock"))
    supplier = any(word in lower for word in ("supplier", "vendor"))
    if supplier and any(word in lower for word in ("short", "late", "approval", "invoice", "price", "overcharge", "overprice", "price discrepancy", "delivery failure", "failure")):
        temporal = True
    if not (temporal or commodity):
        return None
    if not supplier and not commodity and "spend" in lower and any(word in lower for word in ("change", "changed", "trend", "over time")):
        return None  # Preserve the existing first-to-latest spend comparison.

    monthly = _frame(workspace.get("monthly"))
    supplier_month = _frame(workspace.get("supplier_month"))
    concentration_question = any(term in lower for term in (
        "concentration", "concentrated", "dependence", "dependent", "dependency", "reliance",
        "reliant", "dominant supplier", "top supplier", "supplier share",
        "single supplier", "supplier exposure",
    ))
    if concentration_question:
        supplier_data = _frame(workspace.get("supplier_month"))
        supplier_col = _column(supplier_data, ("supplier", "supplier_name", "vendor", "entity"))
        spend_col = _column(supplier_data, ("spend", "total_spend", "po_total", "purchasing_value", "amount", "order_value"))
        if supplier_data.empty or not supplier_col or not spend_col:
            message = (
                "Supplier concentration cannot be calculated from the available workspace. "
                "Supplier-level spend history is required; order counts alone do not establish "
                "financial dependence."
            )
            return (finish(message) if finish else {"answer": message, "table": None})
        spend_values = _number(supplier_data, spend_col)
        supplier_data = supplier_data.assign(_spend=spend_values)
        supplier_data = supplier_data.dropna(subset=[supplier_col, "_spend"])
        supplier_data = supplier_data[supplier_data["_spend"] >= 0].copy()
        if supplier_data.empty or supplier_data["_spend"].sum() <= 0:
            message = "Supplier concentration is unavailable because supplier-level spend is missing or non-positive."
            return (finish(message) if finish else {"answer": message, "table": None})
        supplier_spend = supplier_data.groupby(supplier_col, dropna=True)["_spend"].sum().sort_values(ascending=False)
        total = float(supplier_spend.sum())
        shares = supplier_spend / total
        hhi = float((shares * 100).pow(2).sum())
        result_table = pd.DataFrame({
            "Supplier": supplier_spend.index.astype(str),
            "Spend": supplier_spend.values,
            "Share of recorded supplier spend (%)": shares.values * 100,
        })
        result_table["Cumulative share (%)"] = result_table["Share of recorded supplier spend (%)"].cumsum()
        top1 = float(shares.iloc[:1].sum() * 100)
        top3 = float(shares.iloc[:3].sum() * 100)
        # HHI is a descriptive concentration indicator, not a legal competition assessment.
        band = "high" if hhi >= 2500 else "moderate" if hhi >= 1500 else "lower"
        message = (
            f"The largest supplier accounts for {top1:.1f}% of recorded supplier spend; "
            f"the top three account for {top3:.1f}%. The spend-based Herfindahl-Hirschman Index "
            f"(HHI) is {hhi:,.0f}, indicating {band} concentration in this dataset across "
            f"{len(supplier_spend)} suppliers. This is a descriptive screening metric, not a "
            "finding of misconduct or a legal market-competition conclusion. It reflects only "
            "suppliers and spend represented in the available records."
        )
        return (finish(message, result_table) if finish else {"answer": message, "table": result_table})

    deterioration_question = any(term in lower for term in (
        "deteriorat", "declin", "worsen", "getting worse", "performance decline",
        "supplier health", "supplier performance trend",
    ))
    if deterioration_question and not supplier_month.empty:
        warning = supplier_early_warning.analyse_supplier_early_warnings(supplier_month)
        if warning["status"] == "success":
            return (finish(warning["message"], warning["signals"].head(30))
                    if finish else {"answer": warning["message"], "table": warning["signals"].head(30)})
        return (finish(warning["message"])
                if finish else {"answer": warning["message"], "table": None})
        frame = supplier_month.copy()
        supplier_col = _column(frame, ("supplier", "supplier_name", "vendor"))
        period_col = _column(frame, ("po_month", "month", "period", "date"))
        if not supplier_col or not period_col:
            message = "Supplier deterioration analysis needs supplier identifiers and dated supplier-month history."
            return (finish(message) if finish else {"answer": message, "table": None})
        frame["_period"] = _period(frame, period_col)
        frame = frame.dropna(subset=[supplier_col, "_period"]).sort_values("_period")
        # Higher values indicate worse performance. Compliance/fill rates are inverted.
        signals = (
            (("late_rate", "late_delivery_rate"), "Late-delivery rate", False),
            (("defect_rate", "defective_rate", "defect_unit_rate"), "Defect rate", False),
            (("non_compliance_rate", "compliance_failure_rate", "noncompliance_rate"), "Compliance-failure rate", False),
            (("approval_delay_rate",), "Approval-delay rate", False),
            (("shortfall_rate", "short_rate"), "Shortfall rate", False),
            (("fill_rate", "delivery_fill_rate"), "Unfilled-quantity rate", True),
            (("compliance_rate",), "Compliance-failure rate", True),
        )
        order_col = _column(frame, ("orders", "order_count", "po_count"))
        trend_rows = []
        for supplier_name, supplier_rows in frame.groupby(supplier_col, dropna=True):
            supplier_rows = supplier_rows.sort_values("_period").copy()
            for aliases, label, invert in signals:
                metric_col = _column(supplier_rows, aliases)
                if not metric_col:
                    continue
                supplier_rows["_signal"] = _number(supplier_rows, metric_col)
                if invert:
                    supplier_rows["_signal"] = 1.0 - supplier_rows["_signal"]
                valid = supplier_rows.dropna(subset=["_signal"]).copy()
                if len(valid) < 6:
                    continue
                early, recent = valid.iloc[:3], valid.iloc[-3:]
                if order_col:
                    early_weights = _number(early, order_col).clip(lower=0).fillna(0)
                    recent_weights = _number(recent, order_col).clip(lower=0).fillna(0)
                    if early_weights.sum() <= 0 or recent_weights.sum() <= 0:
                        continue
                    early_value = float((early["_signal"] * early_weights).sum() / early_weights.sum())
                    recent_value = float((recent["_signal"] * recent_weights).sum() / recent_weights.sum())
                    early_orders, recent_orders = int(early_weights.sum()), int(recent_weights.sum())
                else:
                    early_value, recent_value = float(early["_signal"].mean()), float(recent["_signal"].mean())
                    early_orders, recent_orders = len(early), len(recent)
                delta = recent_value - early_value
                trend_rows.append({
                    "Supplier": str(supplier_name), "Performance measure": label,
                    "Early-period average": early_value, "Recent-period average": recent_value,
                    "Change (percentage points)": delta * 100,
                    "Direction": "Worsened" if delta > 0 else ("Improved" if delta < 0 else "Unchanged"),
                    "Early window": f"{early['_period'].iloc[0]:%Y-%m} to {early['_period'].iloc[-1]:%Y-%m}",
                    "Recent window": f"{recent['_period'].iloc[0]:%Y-%m} to {recent['_period'].iloc[-1]:%Y-%m}",
                    "Early orders": early_orders, "Recent orders": recent_orders,
                })
        if trend_rows:
            trend_table = pd.DataFrame(trend_rows)
            trend_table = trend_table.sort_values(
                ["Direction", "Change (percentage points)"],
                ascending=[True, False],
            )
            worsening = trend_table[trend_table["Direction"] == "Worsened"]
            if worsening.empty:
                message = (
                    "No deterioration was measured across the available supplier-month delivery, "
                    "quality, compliance, approval or fulfilment signals. This does not prove that "
                    "all suppliers are risk-free; unavailable measures and periods are excluded."
                )
            else:
                worst = worsening.iloc[0]
                affected = sorted(worsening["Supplier"].unique())
                message = (
                    f"{len(affected)} supplier(s) show at least one worsening measured performance signal. "
                    f"The largest observed deterioration is {worst['Performance measure'].lower()} for "
                    f"{worst['Supplier']}, up {worst['Change (percentage points)']:.1f} percentage points "
                    f"from {worst['Early window']} to {worst['Recent window']}. "
                    "The comparison uses order-weighted first and latest three-month windows where order counts "
                    "are available. It is a screening trend, not a causal finding or a combined supplier rating."
                )
            return (finish(message, trend_table.head(30)) if finish else {"answer": message, "table": trend_table.head(30)})
        message = (
            "Supplier deterioration cannot be assessed reliably: each performance measure needs at least "
            "six dated monthly observations per supplier, with usable order counts when weighting is available. "
            "Missing metrics are excluded, not treated as zero."
        )
        return (finish(message) if finish else {"answer": message, "table": None})

    if not supplier and _supplier_name(supplier_month, q):
        supplier = True
    commodity_month = _frame(workspace.get("commodity_month"))
    supplemental = workspace.get("supplemental_tables") or {}
    market_prices = _frame(supplemental.get("market_prices"))
    market_question = any(term in lower for term in (
        "market price", "market benchmark", "external benchmark",
        "compare with market", "compare against market", "market comparison",
        "benchmark price", "reference price",
    ))
    if market_question:
        if market_prices.empty:
            message = (
                "External market-price comparison is not available. Connect a market_prices dataset "
                "with dated, sourced commodity prices, currency and unit of measure. Historical "
                "company purchase prices are not external market benchmarks."
            )
            return (finish(message) if finish else {"answer": message, "table": None})
        company = commodity_month.copy()
        product_col = _column(company, ("product", "commodity", "item", "sku"))
        company_date_col = _column(company, ("po_month", "month", "period", "date"))
        company_price_col = _column(company, ("avg_po_unit_price", "average_po_unit_price", "avg_unit_price"))
        company_qty_col = _column(company, ("ordered_qty", "quantity", "ordered_quantity"))
        market_product_col = _column(market_prices, ("product", "commodity", "item", "sku"))
        market_date_col = _column(market_prices, ("market_price_date", "observation_date", "date", "quote_date"))
        market_value_col = _column(market_prices, ("market_price", "benchmark_price", "reference_price", "quoted_price"))
        market_source_col = _column(market_prices, ("market_source", "source", "publisher", "provider"))
        market_source_url_col = _column(market_prices, ("market_source_url", "source_url", "reference_url", "citation_url"))
        market_unit_col = _column(market_prices, ("unit_of_measure", "uom", "unit"))
        market_currency_col = _column(market_prices, ("currency", "currency_code", "cur"))
        required_company = (product_col, company_date_col, company_price_col, company_qty_col)
        required_market = (market_product_col, market_date_col, market_value_col,
                           market_source_col, market_unit_col, market_currency_col)
        if not all(required_company) or not all(required_market):
            message = (
                "Market comparison data is incomplete. Company purchase history needs product, date, "
                "unit price and quantity; market observations need product, observation date, price, "
                "unit, currency and named source."
            )
            return (finish(message) if finish else {"answer": message, "table": None})

        company["_product_key"] = company[product_col].astype("string").str.strip().str.casefold()
        company["_unit_key"] = (
            company[_column(company, ("unit_of_measure", "uom", "unit"))].astype("string").str.strip().str.casefold()
            if _column(company, ("unit_of_measure", "uom", "unit")) else ""
        )
        company_currency_col = _column(company, ("currency", "cur"))
        company["_currency_key"] = (
            company[company_currency_col].astype("string").str.strip().str.upper()
            if company_currency_col else str(currency).upper()
        )
        company["_period"] = _period(company, company_date_col).dt.to_period("M").astype("string")
        company["_price"] = _number(company, company_price_col)
        company["_quantity"] = _number(company, company_qty_col)
        company = company.dropna(subset=["_product_key", "_period", "_price", "_quantity"])
        company = company[(company["_product_key"] != "") & (company["_price"] > 0) & (company["_quantity"] > 0)].copy()
        company["_weighted_value"] = company["_price"] * company["_quantity"]

        market = market_prices.copy()
        market["_product_key"] = market[market_product_col].astype("string").str.strip().str.casefold()
        market["_unit_key"] = market[market_unit_col].astype("string").str.strip().str.casefold()
        market["_currency_key"] = market[market_currency_col].astype("string").str.strip().str.upper()
        market["_source"] = market[market_source_col].astype("string").str.strip()
        market["_source_url"] = (market[market_source_url_col].astype("string").str.strip()
                                 if market_source_url_col else "")
        market["_observation_date"] = _period(market, market_date_col)
        market["_period"] = market["_observation_date"].dt.to_period("M").astype("string")
        market["_price"] = _number(market, market_value_col)
        market = market.dropna(subset=["_product_key", "_unit_key", "_currency_key", "_source", "_period", "_price"])
        market = market[(market["_product_key"] != "") & (market["_unit_key"] != "")
                        & (market["_currency_key"] != "") & (market["_source"] != "")
                        & (market["_price"] > 0)].copy()

        market_region_col = _column(market, ("market_region", "region", "state", "location", "market"))
        company_region_col = _column(company, ("region", "delivery_region", "state", "location", "branch", "delivery_location"))
        market_grade_col = _column(market, ("quality_grade", "grade", "quality", "specification"))
        company_grade_col = _column(company, ("quality_grade", "grade", "quality", "specification"))
        if market_region_col and not company_region_col:
            message = "Market records are region-specific but company purchase history has no comparable location field; regional benchmarks are withheld."
            return (finish(message) if finish else {"answer": message, "table": None})
        if market_grade_col and not company_grade_col and market[market_grade_col].notna().any():
            message = "Market records include quality grades but company purchase history has no comparable grade; quality-sensitive benchmark comparisons are withheld."
            return (finish(message) if finish else {"answer": message, "table": None})

        keys = ["_product_key", "_unit_key", "_currency_key", "_period"]
        if market_region_col and company_region_col:
            market["_region_key"] = market[market_region_col].astype("string").str.strip().str.casefold()
            company["_region_key"] = company[company_region_col].astype("string").str.strip().str.casefold()
            for frame in (market, company):
                frame["_region_key"] = frame["_region_key"].replace(
                    {"": pd.NA, "nan": pd.NA, "none": pd.NA, "<na>": pd.NA}
                )
            keys.append("_region_key")
        if market_grade_col and company_grade_col:
            market["_grade_key"] = market[market_grade_col].astype("string").str.strip().str.casefold()
            company["_grade_key"] = company[company_grade_col].astype("string").str.strip().str.casefold()
            for frame in (market, company):
                frame["_grade_key"] = frame["_grade_key"].replace(
                    {"": pd.NA, "nan": pd.NA, "none": pd.NA, "<na>": pd.NA}
                )
            keys.append("_grade_key")
        # A missing region or grade is not a wildcard and cannot establish
        # comparability with another observation.
        company = company.dropna(subset=keys)
        market = market.dropna(subset=keys)

        company_group = company.groupby(keys, dropna=False).agg(
            company_value=("_weighted_value", "sum"), company_quantity=("_quantity", "sum")
        ).reset_index()
        company_group["company_price"] = company_group["company_value"] / company_group["company_quantity"]
        market_group = market.groupby(keys, dropna=False).agg(
            market_price=("_price", "mean"),
            market_observations=("_price", "size"),
            latest_market_observation=("_observation_date", "max"),
            sources=("_source", lambda values: "; ".join(sorted(set(values.astype(str))))),
            source_references=("_source_url", lambda values: "; ".join(sorted(set(
                str(value).strip() for value in values
                if str(value).strip() and str(value).strip().casefold() not in ("nan", "none", "<na>")
            )))),
        ).reset_index()
        compared = company_group.merge(market_group, on=keys, how="inner", validate="one_to_one")
        if compared.empty:
            message = (
                "No comparable company and external market observations share the same commodity, "
                "month, unit and currency (plus location/quality where available). Seepsight will not "
                "convert currencies or assume different units or grades are equivalent."
            )
            return (finish(message) if finish else {"answer": message, "table": None})
        # Select the latest common observation independently for each
        # commodity/unit/currency/location/quality combination. A single
        # global latest month would silently drop products with older but
        # still valid matched evidence.
        comparison_dimensions = [key for key in keys if key != "_period"]
        compared["_latest_common_period"] = compared.groupby(
            comparison_dimensions, dropna=False
        )["_period"].transform("max")
        compared = compared[
            compared["_period"] == compared["_latest_common_period"]
        ].copy()
        compared["Difference"] = compared["company_price"] - compared["market_price"]
        compared["Difference (%)"] = (
            compared["Difference"] / compared["market_price"].replace(0, float("nan")) * 100
        )
        compared["Product"] = compared["_product_key"]
        compared["Unit"] = compared["_unit_key"]
        compared["Currency"] = compared["_currency_key"]
        compared["Comparison month"] = compared["_period"]
        compared["Latest market observation"] = compared["latest_market_observation"].dt.strftime("%Y-%m-%d")
        compared = compared.rename(columns={
            "company_price": "Company average purchase price",
            "market_price": "External market reference price",
            "market_observations": "Market observations",
            "sources": "Market sources",
            "source_references": "Market source references",
            "_region_key": "Comparable region",
            "_grade_key": "Quality grade",
        })
        display_cols = ["Product", "Comparison month", "Currency", "Unit",
                        "Company average purchase price", "External market reference price",
                        "Difference", "Difference (%)", "Latest market observation",
                        "Market observations", "Market sources", "Market source references"]
        for optional in ("Comparable region", "Quality grade"):
            if optional in compared.columns:
                display_cols.insert(2, optional)
        table = compared[display_cols].sort_values("Difference (%)", ascending=False).reset_index(drop=True)
        top = table.iloc[0]
        direction = "above" if top["Difference"] > 0 else ("below" if top["Difference"] < 0 else "in line with")
        message = (
            f"For {top['Product']} in {top['Comparison month']}, the company's quantity-weighted recorded purchase price "
            f"was {direction} the supplied external market reference by {top['Difference (%)']:+.1f}% "
            f"({top['Currency']} {top['Difference']:,.2f} per {top['Unit']}). "
            "This is a reference comparison, not proof of overpayment or savings: validate quality, "
            "delivery terms, taxes, geography, source methodology and observation dates before acting."
        )
        return (finish(message, table) if finish else {"answer": message, "table": table})
    seasonal_question = any(word in lower for word in ("season", "seasonal", "same time every year"))
    commodity_price_question = any(word in lower for word in (
        "price", "unit cost", "purchase cost", "buying cost", "buying price",
        "purchase timing", "best time to buy", "cheapest", "cheaper", "cheap",
        "expensive", "harvest", "market benchmark",
    ))
    # Allow a user to ask about a named product (for example, "When is maize cheapest?")
    # without requiring the words commodity/product in the question.
    if not commodity and not supplier and not commodity_month.empty:
        known_product_col = _column(commodity_month, ("product", "commodity", "item", "sku"))
        if known_product_col:
            commodity = any(
                str(name).strip() and str(name).casefold() in lower
                for name in commodity_month[known_product_col].dropna().unique()
            )
    if commodity and commodity_month.empty:
        message = ("Commodity-level history is not available in this saved analysis. "
                   "Map the product/commodity field in the source data and rerun the analysis; "
                   "I will not guess which commodity is riskiest from supplier totals alone.")
        return (finish(message) if finish else {"answer": message, "table": None})

    if commodity and commodity_price_question and not commodity_month.empty:
        frame = commodity_month.copy()
        entity_col = _column(frame, ("product", "commodity", "item", "sku"))
        period_col = _column(frame, ("po_month", "month", "period", "date"))
        price_col = _column(frame, ("avg_po_unit_price", "average_po_unit_price", "avg_unit_price"))
        quantity_col = _column(frame, ("ordered_qty", "quantity", "ordered_quantity"))
        if not all((entity_col, period_col, price_col, quantity_col)):
            message = (
                "Commodity purchase-price history is incomplete. Seepsight needs a product, "
                "purchase date, agreed unit price and ordered quantity to compare historical buying prices."
            )
            return (finish(message) if finish else {"answer": message, "table": None})
        frame["_period"] = _period(frame, period_col)
        frame["_price"] = _number(frame, price_col)
        frame["_quantity"] = _number(frame, quantity_col)
        frame = frame.dropna(subset=["_period", entity_col, "_price", "_quantity"])
        frame = frame[frame["_price"].gt(0) & frame["_quantity"].gt(0)].copy()
        if frame.empty:
            message = (
                "No usable commodity purchase-price observations are available. "
                "Check that positive purchase prices, quantities and order dates were mapped."
            )
            return (finish(message) if finish else {"answer": message, "table": None})
        unit_col = _column(frame, ("unit_of_measure", "uom", "unit"))
        frame["_unit"] = (
            frame[unit_col].fillna("Not recorded").astype(str).str.strip()
            if unit_col else "Not recorded"
        )
        # Currency is part of the comparison grain. Never combine unlike currencies.
        currency_col = _column(frame, ("currency", "cur"))
        frame["_currency"] = (
            frame[currency_col].fillna("").astype(str).str.strip().str.upper()
            if currency_col else str(currency).strip().upper()
        )
        frame = frame[frame["_currency"].ne("") &
                      ~frame["_currency"].str.casefold().isin(("nan", "none", "<na>"))].copy()
        named_product = next(
            (str(name) for name in frame[entity_col].dropna().unique()
             if str(name).casefold() in lower),
            None,
        )
        if named_product:
            frame = frame[frame[entity_col].astype(str).str.casefold() == named_product.casefold()].copy()
        regional_question = any(word in lower for word in (
            "regional", "region", "across states", "between states",
            "which state", "which location", "where is", "cheapest region",
        ))
        if regional_question:
            region_col = _column(frame, (
                "region", "delivery_region", "state", "location", "branch",
                "delivery_location", "market_location",
            ))
            if not region_col:
                message = (
                    "Regional commodity comparison is unavailable because the saved commodity history "
                    "does not contain a recognised region, state, location or branch field. "
                    "Map a consistent purchasing or delivery location and rerun the analysis."
                )
                return (finish(message) if finish else {"answer": message, "table": None})
            frame["_region"] = frame[region_col].astype(str).str.strip()
            frame = frame[frame[region_col].notna() & frame["_region"].ne("") &
                          ~frame["_region"].str.casefold().isin(("unknown", "not recorded", "nan", "none"))].copy()
            frame["_weighted_value"] = frame["_price"] * frame["_quantity"]
            frame["_month_key"] = frame["_period"].dt.to_period("M").astype(str)
            regional_rows = []
            for (product_name, unit_name, currency_name), group in frame.groupby(
                [entity_col, "_unit", "_currency"], dropna=True
            ):
                # Compare only the latest month shared by at least two regions.
                region_months = group.groupby("_month_key")["_region"].nunique()
                common_months = region_months[region_months >= 2]
                if common_months.empty:
                    continue
                latest_month = sorted(common_months.index)[-1]
                period_rows = group[group["_month_key"] == latest_month]
                regional = period_rows.groupby("_region").agg(
                    weighted_value=("_weighted_value", "sum"),
                    quantity=("_quantity", "sum"),
                    orders=("_quantity", "size"),
                ).reset_index()
                regional = regional[regional["quantity"].gt(0)].copy()
                regional["average_purchase_price"] = regional["weighted_value"] / regional["quantity"]
                for _, row in regional.iterrows():
                    regional_rows.append({
                        "Commodity / product": product_name,
                        "Region": row["_region"],
                        "Comparison month": latest_month,
                        "Currency": currency_name,
                        "Unit of measure": unit_name,
                        "Average purchase price": float(row["average_purchase_price"]),
                        "Ordered quantity": float(row["quantity"]),
                        "Orders": int(row["orders"]),
                    })
            if not regional_rows:
                message = (
                    "There are not at least two regions with comparable dated purchase prices "
                    "for the same commodity, unit and currency. Seepsight will not compare "
                    "different periods, units or currencies."
                )
                return (finish(message) if finish else {"answer": message, "table": None})
            table = pd.DataFrame(regional_rows).sort_values(
                ["Commodity / product", "Comparison month", "Average purchase price"]
            ).reset_index(drop=True)
            prefer_low = any(word in lower for word in ("cheapest", "cheaper", "lowest", "lower price"))
            table = table.sort_values("Average purchase price", ascending=prefer_low)
            top = table.iloc[0]
            conclusion = "lowest" if prefer_low else "highest"
            message = (
                f"{top['Commodity / product']} has the {conclusion} recorded buying price among comparable regions in "
                f"{top['Comparison month']}: {top['Region']} at "
                f"{_money(top['Currency'], top['Average purchase price'])} per {top['Unit of measure']}. "
                "This compares recorded company purchase prices, not live regional market quotes. "
                "Check quality, delivery terms, supplier mix and location coverage before acting."
            )
            return (finish(message, table) if finish else {"answer": message, "table": table})
        # A row marked as mixed units cannot support a valid per-unit price comparison.
        frame = frame[~frame["_unit"].str.casefold().eq("mixed units")].copy()
        if frame.empty:
            message = "The selected commodity has mixed units of measure, so Seepsight cannot safely compare its unit prices."
            return (finish(message) if finish else {"answer": message, "table": None})
        price_trend_question = any(word in lower for word in (
            "trend", "movement", "change", "increase", "increased", "rising",
            "rise", "decrease", "decreased", "fall", "falling", "volatility",
        ))
        if price_trend_question:
            # Compare only like-for-like product and unit records. Monthly prices
            # are quantity-weighted; no currency conversion or market benchmark
            # is implied by this historical purchase-price view.
            frame["_weighted_purchase_value"] = frame["_price"] * frame["_quantity"]
            category_col = _column(frame, ("category", "product_category", "commodity_category"))
            group_dimensions = [entity_col]
            if category_col and category_col != entity_col:
                group_dimensions.append(category_col)
            group_dimensions.extend(["_unit", "_currency", "_period"])
            monthly = frame.groupby(group_dimensions, dropna=True).agg(
                weighted_purchase_value=("_weighted_purchase_value", "sum"),
                ordered_quantity=("_quantity", "sum"),
                orders=("orders", "sum") if "orders" in frame else ("_price", "size"),
            ).reset_index()
            monthly["average_purchase_price"] = (
                monthly["weighted_purchase_value"]
                / monthly["ordered_quantity"].replace(0, float("nan"))
            )
            trend_rows = []
            history_dimensions = [entity_col]
            if category_col and category_col != entity_col:
                history_dimensions.append(category_col)
            history_dimensions.extend(["_unit", "_currency"])
            for key, history in monthly.groupby(history_dimensions, dropna=True):
                key_values = key if isinstance(key, tuple) else (key,)
                dimensions = dict(zip(history_dimensions, key_values))
                history = history.sort_values("_period")
                if len(history) < 2:
                    continue
                first = history.iloc[0]
                latest = history.iloc[-1]
                first_price = float(first["average_purchase_price"])
                latest_price = float(latest["average_purchase_price"])
                change = latest_price - first_price
                change_pct = (change / first_price) * 100 if first_price else float("nan")
                monthly_changes = history["average_purchase_price"].pct_change().dropna() * 100
                # Volatility needs at least two observed month-to-month changes.
                # Two prices establish direction, not a stable volatility estimate.
                volatility = (
                    float(monthly_changes.std(ddof=0))
                    if len(monthly_changes) >= 2 else float("nan")
                )
                row = {
                    "Commodity / product": dimensions[entity_col],
                    "Unit of measure": dimensions["_unit"],
                    "Currency": dimensions["_currency"],
                    "First recorded month": first["_period"].strftime("%Y-%m"),
                    "First average purchase price": first_price,
                    "Latest recorded month": latest["_period"].strftime("%Y-%m"),
                    "Latest average purchase price": latest_price,
                    "Change": change,
                    "Change (%)": change_pct,
                    "Monthly price-change volatility (%)": volatility,
                    "Volatility assessment": (
                        "Assessable" if len(monthly_changes) >= 2
                        else "Insufficient: need at least 3 observed months"
                    ),
                    "Months observed": int(len(history)),
                }
                if category_col and category_col != entity_col:
                    row["Category"] = dimensions[category_col]
                trend_rows.append(row)
            if not trend_rows:
                message = "At least two dated purchase-price observations in distinct months for the same product, unit and currency are needed to calculate a price trend."
                return (finish(message) if finish else {"answer": message, "table": None})
            trend_table = pd.DataFrame(trend_rows).sort_values(
                "Change (%)", key=lambda values: values.abs(), ascending=False
            ).head(15)
            volatility_only = "volatility" in lower and not any(
                word in lower for word in ("trend", "movement", "increase", "decrease", "rising", "fall")
            )
            if volatility_only and not trend_table["Volatility assessment"].eq("Assessable").any():
                message = (
                    "Price volatility cannot yet be assessed: each product/unit/currency group needs "
                    "at least three distinct observed months (two month-to-month price changes). "
                    "Two months can show a direction of change, but cannot establish a meaningful "
                    "volatility pattern. Missing months are not filled with zero."
                )
                return (finish(message, trend_table) if finish else {"answer": message, "table": trend_table})
            top = trend_table.iloc[0]
            direction = "increased" if top["Change"] > 0 else (
                "decreased" if top["Change"] < 0 else "was unchanged"
            )
            message = (
                f"{top['Commodity / product']} purchase price {direction} from "
                f"{_money(top['Currency'], top['First average purchase price'])} per {top['Unit of measure']} "
                f"in {top['First recorded month']} to "
                f"{_money(top['Currency'], top['Latest average purchase price'])} per {top['Unit of measure']} "
                f"in {top['Latest recorded month']} ({top['Change (%)']:+.1f}%). "
                + (
                    "Volatility is assessable from at least two observed month-to-month changes. "
                    if trend_table["Volatility assessment"].eq("Assessable").any()
                    else "Volatility is not assessable for every group with fewer than three observed months. "
                )
                + "This is a comparison of recorded historical buying prices, not a live market quote; "
                "check quality, location, delivery terms and source coverage before acting."
            )
            return (finish(message, trend_table) if finish else {"answer": message, "table": trend_table})
        prefer_low = any(word in lower for word in (
            "cheapest", "cheaper", "cheap", "lowest", "best time to buy",
            "favourable", "favorable", "lower price",
        ))
        frame["_calendar_month"] = frame["_period"].dt.month
        frame["_season_entity"] = (frame[entity_col].astype(str) + " [" + frame["_unit"].astype(str) + "] [" + frame["_currency"].astype(str) + "]")
        frame["_metric"] = -frame["_price"] if prefer_low else frame["_price"]
        frame["_weighted_price"] = frame["_price"] * frame["_quantity"]
        grouped = frame.groupby(
            ["_season_entity", entity_col, "_unit", "_currency", "_calendar_month"], dropna=True
        ).agg(
            weighted_price=("_weighted_price", "sum"),
            quantity=("_quantity", "sum"),
            years=("_period", lambda values: values.dt.year.nunique()),
            orders=("orders", "sum") if "orders" in frame.columns else ("_price", "size"),
            price_observations=("price_observations", "sum") if "price_observations" in frame.columns else ("_price", "size"),
        ).reset_index()
        grouped["average_purchase_price"] = grouped["weighted_price"] / grouped["quantity"].replace(0, float("nan"))
        recurring = _recurring_peak_year_counts(frame, "_season_entity")
        grouped["recurring_peak_years"] = grouped.apply(
            lambda row: recurring.get((row["_season_entity"], int(row["_calendar_month"])), 0),
            axis=1,
        )
        grouped = grouped.sort_values("average_purchase_price", ascending=prefer_low)
        table = grouped.rename(columns={
            entity_col: "Commodity / product",
            "_unit": "Unit of measure",
            "_currency": "Currency",
            "_calendar_month": "Calendar month",
            "average_purchase_price": "Average purchase price",
            "recurring_peak_years": "Years with same seasonal price extreme",
            "quantity": "Ordered quantity",
            "orders": "Orders",
            "price_observations": "Price observations",
        })[[
            "Commodity / product", "Unit of measure", "Currency", "Calendar month",
            "Average purchase price", "Years with same seasonal price extreme",
            "Orders", "Ordered quantity", "Price observations",
        ]].head(15)
        top = table.iloc[0]
        month_name = pd.Timestamp(2000, int(top["Calendar month"]), 1).strftime("%B")
        price_text = _money(top["Currency"], top["Average purchase price"])
        extreme = "lowest" if prefer_low else "highest"
        unit_note = (
            " The source did not record a unit of measure; confirm that quantities use a consistent unit before acting."
            if str(top["Unit of measure"]).casefold() == "not recorded" else ""
        )
        if int(top["Years with same seasonal price extreme"]) < 2:
            message = (
                f"{top['Commodity / product']} has its {extreme} recorded average purchase price in {month_name} "
                f"at {price_text} per {top['Unit of measure']}, but this extreme recurs in only "
                f"{int(top['Years with same seasonal price extreme'])} year(s). "
                "This is an observed price point, not evidence of a recurring seasonal buying window."
                + unit_note
            )
        else:
            message = (
                f"{top['Commodity / product']} has its {extreme} historical average purchase price in {month_name} "
                f"at {price_text} per {top['Unit of measure']}; the same calendar-month extreme appears in "
                f"{int(top['Years with same seasonal price extreme'])} observed year(s). "
                "This is a recurring historical buying-price pattern, not proof that harvest, scarcity or any single factor caused it. "
                "Compare quality, location, delivery terms, storage and financing costs before changing purchase timing."
                + unit_note
            )
        return (finish(message, table) if finish else {"answer": message, "table": table})

    if commodity and seasonal_question and not commodity_month.empty:
        frame = commodity_month.copy()
        entity_col = _column(frame, ("product", "commodity", "item", "sku"))
        period_col = _column(frame, ("po_month", "month", "period", "date"))
        if entity_col and period_col:
            frame["_period"] = _period(frame, period_col)
            frame = frame.dropna(subset=["_period", entity_col])
            if not frame.empty:
                metric = _metric(q)
                if "risk" in lower or "risky" in lower:
                    late = _number(frame, "late_rate") if "late_rate" in frame else pd.Series(float("nan"), index=frame.index)
                    fill = _number(frame, "fill_rate") if "fill_rate" in frame else pd.Series(float("nan"), index=frame.index)
                    frame["_metric"] = pd.concat([late, 1.0 - fill], axis=1).max(axis=1)
                    label = "combined delivery-risk signal (higher of late rate or unfilled quantity rate)"
                else:
                    values, label, _ = _monthly_metric(frame, metric, q)
                    if values is None:
                        return None
                    frame["_metric"] = values
                if not frame["_metric"].notna().any():
                    message = "Commodity seasonal metrics are missing; the source needs dated product records and delivery/issue measures."
                    return (finish(message) if finish else {"answer": message, "table": None})
                frame["_calendar_month"] = frame["_period"].dt.month
                # A product label can be reused across categories. Keep those
                # histories distinct so unlike commodities do not create a false
                # recurring peak when their monthly records are combined.
                category_col = _column(frame, ("category", "product_category", "commodity_category"))
                seasonal_key = "_seasonal_entity_key"
                frame[seasonal_key] = frame[entity_col].astype(str)
                group_dimensions = [entity_col]
                if category_col and category_col != entity_col:
                    frame[seasonal_key] = (
                        frame[entity_col].astype(str) + " [" + frame[category_col].fillna("Not recorded").astype(str) + "]"
                    )
                    group_dimensions.append(category_col)
                group_dimensions.append("_calendar_month")
                if "orders" in frame.columns and ("rate" in label or "signal" in label or "days" in label):
                    frame["_metric_weight"] = _number(frame, "orders").where(frame["_metric"].notna(), 0).fillna(0)
                    frame["_weighted_metric"] = frame["_metric"].fillna(0) * frame["_metric_weight"]
                    grouped = frame.groupby(group_dimensions).agg(
                        weighted_total=("_weighted_metric", "sum"),
                        metric_weight=("_metric_weight", "sum"),
                        years=("_period", lambda s: s.dt.year.nunique()),
                        orders=("orders", "sum"),
                    ).reset_index()
                    grouped["metric"] = grouped["weighted_total"] / grouped["metric_weight"].replace(0, float("nan"))
                    grouped = grouped.drop(columns=["weighted_total", "metric_weight"])
                else:
                    grouped = frame.groupby(group_dimensions).agg(
                        metric=("_metric", "mean"),
                        years=("_period", lambda s: s.dt.year.nunique()),
                        orders=("orders", "sum") if "orders" in frame else ("_metric", "size"),
                    ).reset_index()
                peak_year_counts = _recurring_peak_year_counts(frame, seasonal_key)
                grouped["years"] = grouped.apply(
                    lambda row: peak_year_counts.get((
                        row[seasonal_key] if seasonal_key in grouped.columns
                        else str(row[entity_col]), int(row["_calendar_month"])
                    ), 0),
                    axis=1,
                )
                grouped = grouped.sort_values("metric", ascending=False)
                rename_columns = {
                    entity_col: "Commodity / product", "_calendar_month": "Calendar month",
                    "metric": label.title(), "years": "Years observed", "orders": "Orders",
                }
                if category_col and category_col != entity_col:
                    rename_columns[category_col] = "Category"
                table = grouped.rename(columns=rename_columns).drop(
                    columns=[seasonal_key], errors="ignore"
                ).head(15)
                top = table.iloc[0]
                month_name = pd.Timestamp(2000, int(top["Calendar month"]), 1).strftime("%B")
                observed = _format_metric(top[label.title()], label, currency)
                if int(top["Years observed"]) < 2:
                    message = (
                        f"{top['Commodity / product']} has its highest recorded {label} in {month_name} "
                        f"at {observed}, but this month appears in only {int(top['Years observed'])} year of data. "
                        "That is an observed peak, not evidence of a recurring seasonal pattern."
                    )
                else:
                    message = (
                        f"{top['Commodity / product']} has the highest average {label} in {month_name} "
                        f"at {observed}, across {int(top['Years observed'])} observed year(s). "
                        "This supports a recurring pattern in the available records, but does not prove scarcity caused it."
                    )
                return (finish(message, table) if finish else {"answer": message, "table": table})

    if commodity and not commodity_month.empty and not seasonal_question:
        frame = commodity_month.copy()
        entity_col = _column(frame, ("product", "commodity", "item", "sku"))
        period_col = _column(frame, ("po_month", "month", "period", "date"))
        if entity_col:
            frame = frame[frame[entity_col].notna()].copy()
            if frame.empty:
                return None
            metric = _metric(q)
            if "risk" in lower or "risky" in lower:
                late = _number(frame, "late_rate") if "late_rate" in frame else pd.Series(float("nan"), index=frame.index)
                fill = _number(frame, "fill_rate") if "fill_rate" in frame else pd.Series(float("nan"), index=frame.index)
                shortfall = 1.0 - fill
                frame["_metric"] = pd.concat([late, shortfall], axis=1).max(axis=1)
                label = "combined delivery-risk signal (higher of late rate or unfilled quantity rate)"
            else:
                value, label, order = _monthly_metric(frame, metric, q)
                if value is None:
                    return None
                frame["_metric"] = value
            if not frame["_metric"].notna().any():
                message = "Commodity delivery-risk metrics are missing. Seepsight needs recorded late-delivery rates or receipt quantities before it can rank commodity risk."
                return (finish(message) if finish else {"answer": message, "table": None})
            if "orders" in frame.columns:
                frame["_metric_weight"] = _number(frame, "orders").where(frame["_metric"].notna(), 0).fillna(0)
                frame["_weighted_metric"] = frame["_metric"].fillna(0) * frame["_metric_weight"]
                grouped = frame.groupby(entity_col, dropna=True).agg(
                    periods=(period_col, "nunique") if period_col else ("_metric", "size"),
                    weighted_total=("_weighted_metric", "sum"),
                    metric_weight=("_metric_weight", "sum"),
                    orders=("orders", "sum"),
                ).reset_index()
                if "rate" in label or "signal" in label or "days" in label:
                    grouped["metric"] = grouped["weighted_total"] / grouped["metric_weight"].replace(0, float("nan"))
                else:
                    grouped["metric"] = grouped["weighted_total"]
                grouped = grouped.drop(columns=["weighted_total", "metric_weight"])
            else:
                grouped = frame.groupby(entity_col, dropna=True).agg(
                    periods=(period_col, "nunique") if period_col else ("_metric", "size"),
                    metric=("_metric", "mean" if ("rate" in label or "signal" in label or "days" in label) else "sum"),
                    orders=("_metric", "size"),
                ).reset_index()
            grouped = grouped.sort_values("metric", ascending=False)
            table = grouped.head(10).rename(columns={
                entity_col: "Commodity / product",
                "metric": label.title(),
                "periods": "Periods observed",
                "orders": "Orders",
            })
            for source, target in (("short_units", "Short units"), ("potential_exposure", "Potential exposure"),
                                   ("orders_with_shortage", "Orders with shortage"), ("late_orders", "Late orders")):
                if source in frame.columns and source not in grouped.columns:
                    totals = frame.groupby(entity_col, dropna=True)[source].sum()
                    table[target] = table["Commodity / product"].map(totals).fillna(0).values
            top = table.iloc[0]
            message = (
                f"{top['Commodity / product']} has the highest recorded {label} "
                f"at {_format_metric(top[label.title()], label, currency)} across {int(top['Orders'])} order record(s). "
                + (f" The saved records show {float(top['Short units']):,.2f} short unit(s)." if "Short units" in top.index else "")
                + (f" Potential exposure to review is {_money(currency, top['Potential exposure'])}." if "Potential exposure" in top.index else "")
                + " This ranks the saved commodity records; it does not prove why the problem occurred."
            )
            return (finish(message, table) if finish else {"answer": message, "table": table})

    if supplier and seasonal_question and not supplier_month.empty:
        frame = supplier_month.copy()
        supplier_col = _column(frame, ("supplier", "supplier_name", "vendor"))
        period_col = _column(frame, ("po_month", "month", "period", "date"))
        if supplier_col and period_col:
            frame["_period"] = _period(frame, period_col)
            frame = frame.dropna(subset=["_period", supplier_col])
            named_supplier = _requested_supplier(frame, q)
            if named_supplier:
                frame = frame[frame[supplier_col].astype(str).str.casefold() == named_supplier.casefold()]
                if frame.empty:
                    message = f"No supplier-month history was found for {named_supplier} in the active analysis."
                    return (finish(message) if finish else {"answer": message, "table": None})
            if frame.empty:
                message = "No usable supplier-month history is available for this seasonal comparison."
                return (finish(message) if finish else {"answer": message, "table": None})
            if not frame.empty:
                metric = _metric(q)
                values, label, _ = _monthly_metric(frame, metric, q)
                if values is not None:
                    frame["_metric"] = values
                    frame = frame.dropna(subset=["_metric"])
                    if not frame.empty:
                        frame["_calendar_month"] = frame["_period"].dt.month
                        if "orders" in frame.columns and ("rate" in label or "days" in label):
                            frame["_metric_weight"] = _number(frame, "orders").fillna(0).clip(lower=0)
                            frame["_weighted_metric"] = frame["_metric"] * frame["_metric_weight"]
                            grouped = frame.groupby([supplier_col, "_calendar_month"]).agg(
                                weighted_total=("_weighted_metric", "sum"),
                                metric_weight=("_metric_weight", "sum"),
                                years=("_period", lambda s: s.dt.year.nunique()),
                                orders=("orders", "sum"),
                            ).reset_index()
                            grouped["metric"] = grouped["weighted_total"] / grouped["metric_weight"].replace(0, float("nan"))
                            grouped = grouped.drop(columns=["weighted_total", "metric_weight"])
                        else:
                            grouped = frame.groupby([supplier_col, "_calendar_month"]).agg(
                                metric=("_metric", "mean"),
                                years=("_period", lambda s: s.dt.year.nunique()),
                                orders=("orders", "sum") if "orders" in frame.columns else ("_metric", "size"),
                            ).reset_index()
                        grouped = grouped.dropna(subset=["metric"])
                        peak_year_counts = _recurring_peak_year_counts(frame, supplier_col)
                        grouped["years"] = grouped.apply(
                            lambda row: peak_year_counts.get((row[supplier_col], int(row["_calendar_month"])), 0),
                            axis=1,
                        )
                        grouped = grouped.sort_values("metric", ascending=False)
                        if not grouped.empty:
                            table = grouped.rename(columns={
                                supplier_col: "Supplier", "_calendar_month": "Calendar month",
                                "metric": label.title(), "years": "Years observed", "orders": "Orders",
                            }).head(15)
                            top = table.iloc[0]
                            month_name = pd.Timestamp(2000, int(top["Calendar month"]), 1).strftime("%B")
                            observed = _format_metric(top[label.title()], label, currency)
                            qualifier = "For " + str(top["Supplier"]) + ", " if named_supplier else ""
                            if int(top["Years observed"]) < 2:
                                message = (
                                    f"{qualifier}{month_name} has the highest recorded {label} at {observed}, "
                                    f"but this month appears in only {int(top['Years observed'])} year of data. "
                                    "This is an observed peak, not evidence of a recurring seasonal pattern."
                                )
                            else:
                                message = (
                                    f"{qualifier}{top['Supplier']} has the highest average {label} in {month_name} "
                                    f"at {observed}, across {int(top['Years observed'])} observed year(s). "
                                    "This supports a recurring supplier-level calendar pattern in the available records, "
                                    "but does not prove scarcity caused it."
                                )
                            return (finish(message, table) if finish else {"answer": message, "table": table})
                        message = "There are no usable supplier seasonal metrics in the saved history."
                        return (finish(message) if finish else {"answer": message, "table": None})
        message = "Supplier seasonal history is missing a recognised supplier, date or delivery metric."
        return (finish(message) if finish else {"answer": message, "table": None})

    if supplier and supplier_month.empty:
        message = ("Supplier-month history is not available in this saved analysis. "
                   "A supplier and order-date history is required to identify supplier-specific failure periods.")
        return (finish(message) if finish else {"answer": message, "table": None})

    if not supplier_month.empty and supplier and not seasonal_question:
        frame = supplier_month.copy()
        supplier_col = _column(frame, ("supplier", "supplier_name", "vendor"))
        period_col = _column(frame, ("po_month", "month", "period", "date"))
        if supplier_col and period_col:
            frame["_period"] = _period(frame, period_col)
            frame = frame.dropna(subset=["_period"])
            named_supplier = _requested_supplier(frame, q) if supplier else None
            if named_supplier:
                frame = frame[frame[supplier_col].astype(str).str.casefold() == named_supplier.casefold()]
                if frame.empty:
                    message = f"No supplier-month records were found for {named_supplier} in the active analysis."
                    return (finish(message) if finish else {"answer": message, "table": None})
            if not frame.empty:
                metric = _metric(q)
                named_supplier = _supplier_name(frame, q) if supplier else None
                if named_supplier:
                    frame = frame[frame[supplier_col].astype(str).str.casefold() == named_supplier.casefold()]
                asks_when = any(word in lower for word in ("when", "month", "period", "season", "over time"))
                if supplier and not named_supplier and not asks_when and not any(word in lower for word in ("deteriorat", "declin", "worsen")):
                    values, label, _ = _monthly_metric(frame, metric, q)
                    if values is not None:
                        frame["_metric"] = values
                        if frame["_metric"].notna().any():
                            valid_frame = frame[frame["_metric"].notna()].copy()
                            if "orders" in valid_frame.columns and ("rate" in label or "days" in label):
                                valid_frame["_metric_weight"] = _number(valid_frame, "orders").where(valid_frame["_metric"].notna(), 0).fillna(0)
                                valid_frame["_weighted_metric"] = valid_frame["_metric"].fillna(0) * valid_frame["_metric_weight"]
                                grouped = valid_frame.groupby(supplier_col).agg(
                                    weighted_total=("_weighted_metric", "sum"),
                                    metric_weight=("_metric_weight", "sum"),
                                    orders=("orders", "sum"),
                                ).reset_index()
                                grouped["metric"] = grouped["weighted_total"] / grouped["metric_weight"].replace(0, float("nan"))
                                grouped = grouped.drop(columns=["weighted_total", "metric_weight"])
                            else:
                                grouped = valid_frame.groupby(supplier_col).agg(
                                    metric=("_metric", "sum"),
                                    orders=("orders", "sum") if "orders" in valid_frame else ("_metric", "size"),
                                ).reset_index()
                            grouped = grouped.sort_values("metric", ascending=False).rename(columns={
                                supplier_col: "Supplier", "metric": label.title()
                            })
                            table = grouped.head(10)
                            top = table.iloc[0]
                            message = (
                                f"{top['Supplier']} has the highest recorded {label} across the saved supplier-month history "
                                f"at {_format_metric(top[label.title()], label, currency)}. The ranking uses the available order records; "
                                "it does not establish the cause of the supplier's performance."
                            )
                            return (finish(message, table) if finish else {"answer": message, "table": table})
                if any(word in lower for word in ("deteriorat", "declin", "worsen")):
                    values, label, _ = _monthly_metric(frame, metric, q)
                    if values is not None:
                        frame["_metric"] = values
                        trend_rows = []
                        for supplier_name, supplier_rows in frame.groupby(supplier_col):
                            supplier_rows = supplier_rows.dropna(subset=["_metric"]).sort_values("_period")
                            if len(supplier_rows) < 6:
                                continue
                            early = float(supplier_rows["_metric"].iloc[:3].mean())
                            recent = float(supplier_rows["_metric"].iloc[-3:].mean())
                            trend_rows.append({
                                "Supplier": supplier_name,
                                "Early-period average": early,
                                "Recent-period average": recent,
                                "Change": recent - early,
                                "Early window": f"{supplier_rows['_period'].iloc[0]:%Y-%m} to {supplier_rows['_period'].iloc[2]:%Y-%m}",
                                "Recent window": f"{supplier_rows['_period'].iloc[-3]:%Y-%m} to {supplier_rows['_period'].iloc[-1]:%Y-%m}",
                            })
                        if trend_rows:
                            trend_table = pd.DataFrame(trend_rows).sort_values("Change", ascending=False)
                            top = trend_table.iloc[0]
                            delta = float(top["Change"])
                            if "rate" in label:
                                change_text = f"{delta * 100:.1f} percentage points"
                            elif "days" in label:
                                change_text = f"{delta:.2f} day(s)"
                            else:
                                change_text = _format_metric(abs(delta), label, currency)
                            message = (
                                f"{top['Supplier']}'s {label} worsened by {change_text} between "
                                f"{top['Early window']} and {top['Recent window']}, comparing the first and latest "
                                "three-month windows in the saved supplier history. This is a performance trend, "
                                "not evidence of the cause."
                            )
                            return (finish(message, trend_table.head(10)) if finish else {"answer": message, "table": trend_table.head(10)})
                        message = "There are not at least six months of supplier history for a reliable early-versus-recent trend comparison."
                        return (finish(message) if finish else {"answer": message, "table": None})
                values, label, order = _monthly_metric(frame, metric, q)
                if values is not None:
                    frame["_metric"] = values
                    if not frame["_metric"].notna().any():
                        message = "The saved supplier-month table does not contain the fields needed for this trend. Missing metrics are not treated as zero."
                        return (finish(message) if finish else {"answer": message, "table": None})
                    frame["_month"] = frame["_period"].dt.strftime("%Y-%m")
                    ranked = frame.sort_values("_metric", ascending=False).copy()
                    # For fill-rate questions, a lower fill rate means a larger shortfall.
                    if metric == "shortfall" and "shortfall_rate" not in frame:
                        fill_col = _column(frame, ("fill_rate", "delivery_fill_rate"))
                        if fill_col:
                            ranked["_metric"] = 1.0 - _number(ranked, fill_col)
                    table = ranked[[supplier_col, "_month", "_metric"] + [
                        col for col in ("orders", "spend", "late_rate", "late_orders", "fill_rate", "short_units", "shortfall_rate", "price_variance_orders", "price_variance_exposure", "slow_approval_orders", "approval_delay_rate", "potential_exposure", "avg_days_late", "avg_approval_days")
                        if col in ranked.columns
                    ]].head(18).rename(columns={
                        supplier_col: "Supplier", "_month": "Month", "_metric": label.title()
                    })
                    top = table.iloc[0]
                    message = (
                        f"The highest recorded {label} in the saved supplier-month analysis was "
                        f"{top['Month']} for {top['Supplier']} at {_format_metric(top[label.title()], label, currency)}. "
                        "This identifies when the recorded supplier issue was highest; it does not establish scarcity as the cause."
                    )
                    if named_supplier:
                        message = f"For {named_supplier}, " + message[0].lower() + message[1:]
                    return (finish(message, table) if finish else {"answer": message, "table": table})

    if not monthly.empty and temporal:
        frame = monthly.copy()
        period_col = _column(frame, ("po_month", "month", "period", "date"))
        if period_col:
            frame["_period"] = _period(frame, period_col)
            frame = frame.dropna(subset=["_period"])
            if not frame.empty:
                metric = _metric(q)
                values, label, order = _monthly_metric(frame, metric, q)
                if values is not None:
                    frame["_metric"] = values
                    if not frame["_metric"].notna().any():
                        message = "The saved monthly table does not contain the fields needed for this trend. Missing metrics are not treated as zero."
                        return (finish(message) if finish else {"answer": message, "table": None})
                    frame["_month_name"] = frame["_period"].dt.month_name()
                    # A seasonal claim requires at least two years of observations.
                    years = frame["_period"].dt.year.nunique()
                    if any(word in lower for word in ("season", "seasonal", "same time every year")):
                        frame["_calendar_month"] = frame["_period"].dt.month
                        frame["_year"] = frame["_period"].dt.year
                        annual_max = frame.groupby("_year")["_metric"].transform("max")
                        annual_peaks = frame.loc[
                            frame["_metric"].eq(annual_max), ["_year", "_calendar_month"]
                        ].drop_duplicates()
                        unique_peak_years = annual_peaks.groupby("_year")["_calendar_month"].nunique()
                        annual_peaks = annual_peaks[
                            annual_peaks["_year"].isin(unique_peak_years[unique_peak_years == 1].index)
                        ]
                        annual_peak_years = annual_peaks.groupby("_calendar_month")["_year"].nunique()
                        if "orders" in frame.columns and ("rate" in label or "days" in label or "signal" in label):
                            frame["_metric_weight"] = _number(frame, "orders").where(frame["_metric"].notna(), 0).fillna(0)
                            frame["_weighted_metric"] = frame["_metric"].fillna(0) * frame["_metric_weight"]
                            grouped = frame.groupby("_calendar_month").agg(
                                weighted_total=("_weighted_metric", "sum"),
                                metric_weight=("_metric_weight", "sum"),
                                years=("_period", lambda s: s.dt.year.nunique()),
                                orders=("orders", "sum"),
                            ).reset_index()
                            grouped["value"] = grouped["weighted_total"] / grouped["metric_weight"].replace(0, float("nan"))
                            grouped = grouped.drop(columns=["weighted_total", "metric_weight"])
                        else:
                            grouped = frame.groupby("_calendar_month").agg(
                                value=("_metric", "mean"),
                                years=("_period", lambda s: s.dt.year.nunique()),
                                orders=("orders", "sum") if "orders" in frame else ("_metric", "size"),
                            ).reset_index()
                        grouped["years"] = grouped["_calendar_month"].map(annual_peak_years).fillna(0).astype(int)
                        grouped = grouped.sort_values("value", ascending=False)
                        value_column = f"Average {label}"
                        table = grouped.rename(columns={
                            "_calendar_month": "Calendar month",
                            "value": value_column,
                            "years": "Years observed",
                            "orders": "Orders",
                        })
                        top = table.iloc[0]
                        month_name = pd.Timestamp(2000, int(top["Calendar month"]), 1).strftime("%B")
                        observed = _format_metric(top[value_column], label, currency)
                        if int(top["Years observed"]) < 2:
                            message = (
                                f"{month_name} has the highest recorded {label} in the available data at {observed}, "
                                f"but it was the highest-risk month in only {int(top['Years observed'])} year(s). This is a peak observed month, "
                                "not enough evidence to establish a recurring seasonal pattern."
                            )
                        else:
                            message = (
                                f"{month_name} was the highest {label} month in "
                                f"{int(top['Years observed'])} observed year(s), with an overall average of {observed}. This supports a recurring "
                                "calendar-month pattern in the available history, but does not prove scarcity caused it."
                            )
                    else:
                        ranked = frame.sort_values("_metric", ascending=False)
                        table = ranked[[period_col, "_metric"] + [
                            col for col in ("orders", "spend", "late_rate", "late_orders", "fill_rate", "short_units", "shortfall_rate", "price_variance_orders", "price_variance_exposure", "slow_approval_orders", "approval_delay_rate", "potential_exposure", "avg_days_late", "avg_approval_days")
                            if col in ranked.columns
                        ]].rename(columns={period_col: "Period", "_metric": label.title()})
                        top = ranked.iloc[0]
                        message = (
                            f"{top['_period'].strftime('%Y-%m')} has the highest recorded {label} "
                            f"in the available monthly analysis."
                        )
                        if years < 2 and any(word in lower for word in ("season", "seasonal")):
                            message += " Only one year is available, so this is not proof of seasonality."
                    return (finish(message, table) if finish else {"answer": message, "table": table})
    return None