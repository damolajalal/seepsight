"""Supplier price dispersion from exact, company-scoped historical price records.

Comparisons are isolated by item, unit, currency and source type. The output is
a sourcing review signal, not proof of overcharging or a current market quote.
"""
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from statistics import median


def _text(value):
    if value is None:
        return ""
    try:
        import pandas as pd
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass
    return str(value).strip()


def _price(value):
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return amount if amount.is_finite() and amount > 0 else None


def analyse_supplier_price_dispersion(
    history,
    threshold=Decimal("0.15"),
    minimum_observations=2,
    minimum_suppliers=2,
):
    """Compare supplier median prices only where each supplier has enough data."""
    try:
        threshold = Decimal(str(threshold))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError("threshold must be a finite number between 0 and 1.") from exc
    if not threshold.is_finite() or threshold < 0 or threshold >= 1:
        raise ValueError("threshold must be a finite number between 0 and 1.")
    if not isinstance(minimum_observations, int) or minimum_observations < 2:
        raise ValueError("minimum_observations must be at least 2.")
    if not isinstance(minimum_suppliers, int) or minimum_suppliers < 2:
        raise ValueError("minimum_suppliers must be at least 2.")
    if not isinstance(history, (list, tuple)):
        raise TypeError("history must be a list or tuple of price records.")

    groups = defaultdict(lambda: defaultdict(list))
    for row in history:
        if not isinstance(row, dict):
            continue
        item = _text(row.get("item"))
        unit = _text(row.get("unit"))
        currency = _text(row.get("currency")).upper()
        supplier_id = _text(row.get("supplier_id"))
        supplier_name = _text(row.get("supplier"))
        supplier_key = supplier_id or supplier_name
        amount = _price(row.get("price"))
        observed = _text(row.get("observed_on"))
        source_type = _text(row.get("source_type")).lower() or "unspecified"
        if not item or not unit or len(currency) != 3 or not currency.isalpha():
            continue
        if not supplier_key or amount is None or not observed:
            continue
        key = (item.casefold(), unit, currency, source_type)
        groups[key][supplier_key].append({
            "supplier_id": supplier_id or None,
            "supplier": supplier_name or supplier_id,
            "price": amount,
            "observed_on": observed,
            "price_record_id": _text(row.get("price_record_id")) or None,
            "source_reference": _text(row.get("source_reference")) or None,
        })

    comparisons = []
    insufficient = []
    for (item_key, unit, currency, source_type), suppliers in groups.items():
        eligible = []
        for supplier_key, records in suppliers.items():
            if len(records) < minimum_observations:
                continue
            prices = [record["price"] for record in records]
            eligible.append({
                "supplier_key": supplier_key,
                "supplier_id": records[0]["supplier_id"],
                "supplier": records[0]["supplier"],
                "median_price": median(prices),
                "observation_count": len(records),
                "evidence": [
                    {
                        "price_record_id": record["price_record_id"],
                        "source_reference": record["source_reference"],
                        "observed_on": record["observed_on"],
                        "price": format(record["price"], "f"),
                    }
                    for record in records
                ],
            })
        eligible.sort(key=lambda row: (row["median_price"], row["supplier_key"].casefold()))
        if len(eligible) < minimum_suppliers:
            insufficient.append({
                "item_key": item_key, "unit": unit, "currency": currency,
                "source_type": source_type,
                "supplier_count_with_sufficient_history": len(eligible),
                "reason": (
                    f"At least {minimum_suppliers} suppliers with "
                    f"{minimum_observations} observations each are required; "
                    f"{len(eligible)} supplier(s) qualify."
                ),
            })
            continue
        prices = [row["median_price"] for row in eligible]
        centre = Decimal(str(median(prices)))
        lowest, highest = prices[0], prices[-1]
        spread = (highest - lowest) / centre if centre > 0 else Decimal("0")
        status = "high_dispersion" if spread > threshold else "within_tolerance"
        comparisons.append({
            "item": eligible[0]["supplier"] and next(
                (_text(row.get("item")) for row in history
                 if isinstance(row, dict) and _text(row.get("item")).casefold() == item_key),
                item_key,
            ),
            "unit": unit,
            "currency": currency,
            "source_type": source_type,
            "status": status,
            "spread_percent": format(spread * 100, ".2f"),
            "threshold_percent": format(threshold * 100, ".2f"),
            "supplier_count": len(eligible),
            "suppliers": [
                {
                    "supplier_id": row["supplier_id"],
                    "supplier": row["supplier"],
                    "median_price": format(row["median_price"], "f"),
                    "observation_count": row["observation_count"],
                    "evidence": row["evidence"],
                }
                for row in eligible
            ],
            "interpretation": (
                "Supplier median prices differ materially within the same item, unit, currency and source type. "
                "Review specification, delivery terms, quality, timing and contract conditions before negotiating."
                if status == "high_dispersion"
                else "Observed supplier median prices are within the configured dispersion tolerance."
            ),
            "limitations": [
                "Historical purchase prices are not current market benchmarks.",
                "Price differences do not establish overcharging, collusion or supplier misconduct.",
                "Supplier comparability depends on equivalent specifications, delivery terms, quality and timing.",
            ],
        })
    comparisons.sort(key=lambda row: (
        row["status"] != "high_dispersion",
        -float(row["spread_percent"]),
        row["item"].casefold(),
        row["unit"],
        row["currency"],
    ))
    return {
        "status": "success" if comparisons else "insufficient_data",
        "comparisons": comparisons,
        "insufficient_groups": insufficient,
        "comparison_count": len(comparisons),
        "high_dispersion_count": sum(row["status"] == "high_dispersion" for row in comparisons),
        "source_scope": "company historical price records",
    }


def format_supplier_price_dispersion(result):
    if not isinstance(result, dict) or result.get("status") != "success":
        details = (result or {}).get("insufficient_groups", []) if isinstance(result, dict) else []
        if details:
            return "Supplier price dispersion is not assessable with the current history. " + " ".join(
                row["reason"] for row in details[:5]
            )
        return "Supplier price dispersion is unavailable: insufficient compatible historical price records."
    lines = [
        "## Supplier price dispersion",
        f"- Comparable item/unit/currency/source groups: {result['comparison_count']}.",
        f"- Groups above the configured dispersion threshold: {result['high_dispersion_count']}.",
        "- Source: company historical price records, not external current-market benchmarks.",
    ]
    for group in result["comparisons"][:20]:
        lines.append(
            f"- [{group['status'].replace('_', ' ').upper()}] {group['item']} · "
            f"{group['unit']} · {group['currency']} · {group['source_type']}: "
            f"{group['spread_percent']}% spread across {group['supplier_count']} suppliers."
        )
        for supplier in group["suppliers"]:
            lines.append(
                f"  - {supplier['supplier']}: median {supplier['median_price']} "
                f"({supplier['observation_count']} observations)."
            )
            refs = [
                row["source_reference"] or row["price_record_id"]
                for row in supplier["evidence"]
                if row["source_reference"] or row["price_record_id"]
            ]
            if refs:
                lines.append("    Evidence: " + ", ".join(list(dict.fromkeys(refs))[:12]))
        lines.append("  " + group["interpretation"])
        lines.append("  Review equivalent specification, quality, delivery and timing before taking action.")
    lines.append(
        "Price dispersion is a sourcing review signal, not proof of overcharging or misconduct. "
        "No supplier contact or purchasing change has been made."
    )
    return "\n".join(lines)
