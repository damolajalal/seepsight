"""Historical procurement price comparison with explicit evidence requirements.

Comparisons are limited to the same item, exact unit and currency. No FX or
unit conversion is inferred. Results are decision support, not a market quote.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from statistics import median


MINIMUM_HISTORY_RECORDS = 3
DEFAULT_TOLERANCE = Decimal("0.05")


def _text(value):
    return str(value or "").strip()


def _price(value):
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return amount if amount.is_finite() and amount > 0 else None


def _date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(_text(value)[:10])
    except (TypeError, ValueError):
        return None


def compare_quote(item, unit, currency, quote_price, history, supplier=None,
                  minimum_records=MINIMUM_HISTORY_RECORDS, tolerance=DEFAULT_TOLERANCE):
    """Compare a quote with sufficient compatible historical observations.

    Returns a dictionary with status high/fair/low/insufficient_data, the
    historical median, percentage difference and the exact evidence rows used.
    """
    item_key = _text(item).casefold()
    unit_key = _text(unit)
    currency_key = _text(currency).upper()
    quote = _price(quote_price)
    if not item_key or not unit_key or len(currency_key) != 3 or not currency_key.isalpha():
        raise ValueError("Item, unit and a three-letter currency code are required.")
    if quote is None:
        raise ValueError("Quote price must be a positive finite number.")
    if not isinstance(minimum_records, int) or minimum_records < 3:
        raise ValueError("At least three historical records are required.")
    try:
        threshold = Decimal(str(tolerance))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError("Tolerance must be a number between 0 and 1.") from exc
    if not threshold.is_finite() or threshold < 0 or threshold >= 1:
        raise ValueError("Tolerance must be a number between 0 and 1.")
    if not isinstance(history, (list, tuple)):
        raise TypeError("History must be a list of historical price records.")

    compatible = []
    for row in history:
        if not isinstance(row, dict):
            continue
        if _text(row.get("item")).casefold() != item_key:
            continue
        if _text(row.get("unit")) != unit_key:
            continue
        if _text(row.get("currency")).upper() != currency_key:
            continue
        amount = _price(row.get("price"))
        observed = _date(row.get("observed_on"))
        if amount is None or observed is None:
            continue
        compatible.append({
            "price_record_id": _text(row.get("price_record_id")) or None,
            "item": _text(row.get("item")),
            "unit": unit_key,
            "currency": currency_key,
            "price": format(amount, "f"),
            "observed_on": observed.isoformat(),
            "supplier": _text(row.get("supplier")) or None,
            "market": _text(row.get("market")) or None,
            "source_type": _text(row.get("source_type")) or "unspecified",
            "source_reference": _text(row.get("source_reference")) or None,
        })

    compatible.sort(key=lambda row: (row["observed_on"], row["price_record_id"] or ""))
    if len(compatible) < minimum_records:
        return {
            "status": "insufficient_data",
            "reason": (
                f"At least {minimum_records} compatible historical records are required; "
                f"only {len(compatible)} were found."
            ),
            "item": _text(item),
            "unit": unit_key,
            "currency": currency_key,
            "quote_price": format(quote, "f"),
            "historical_record_count": len(compatible),
            "historical_median": None,
            "difference_percent": None,
            "tolerance_percent": str(threshold * 100),
            "evidence": compatible,
        }

    historical_prices = [Decimal(row["price"]) for row in compatible]
    reference = Decimal(str(median(historical_prices)))
    difference = (quote - reference) / reference
    if difference > threshold:
        status = "high"
    elif difference < -threshold:
        status = "low"
    else:
        status = "fair"

    return {
        "status": status,
        "reason": (
            f"Quote is {status} against the median of {len(compatible)} "
            f"compatible historical observations."
        ),
        "item": _text(item),
        "unit": unit_key,
        "currency": currency_key,
        "supplier": _text(supplier) or None,
        "quote_price": format(quote, "f"),
        "historical_median": format(reference, "f"),
        "difference_percent": format(difference * 100, ".2f"),
        "tolerance_percent": format(threshold * 100, "f"),
        "historical_record_count": len(compatible),
        "evidence": compatible,
    }
