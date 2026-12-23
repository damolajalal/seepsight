"""Historical procurement price comparison with explicit evidence requirements.

Comparisons are limited to the same item, exact unit and currency. No FX or
unit conversion is inferred. Results are decision support, not a market quote.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from statistics import median

import pandas as pd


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


def build_purchase_order_price_records(ledger, currency, source_dataset_id=None):
    """Extract only purchase-order prices with complete item/unit/date context."""
    if not isinstance(ledger, pd.DataFrame):
        raise TypeError("Purchase-order price extraction requires a DataFrame.")
    currency_key = _text(currency).upper()
    if len(currency_key) != 3 or not currency_key.isalpha():
        return []
    required = {"product", "unit_of_measure", "po_unit_price", "po_date"}
    if not required.issubset(ledger.columns):
        return []
    def cell_text(value):
        try:
            if pd.isna(value):
                return ""
        except (TypeError, ValueError):
            pass
        return _text(value)

    records, occurrences = [], {}
    for _, row in ledger.iterrows():
        item, unit = cell_text(row.get("product")), cell_text(row.get("unit_of_measure"))
        amount, observed = _price(row.get("po_unit_price")), _date(row.get("po_date"))
        if (
            not item or not unit or amount is None
            or observed is None or pd.isna(observed)
        ):
            continue
        supplier, po_id = cell_text(row.get("supplier")), cell_text(row.get("po_id"))
        identity = (po_id.casefold(), supplier.casefold(), item.casefold(), unit,
                    currency_key, observed.isoformat(), format(amount, "f"))
        occurrence = occurrences.get(identity, 0)
        occurrences[identity] = occurrence + 1
        import hashlib
        key = "\x1f".join((*identity, str(occurrence)))
        records.append({
            "item": item, "unit": unit, "price": format(amount, "f"),
            "currency": currency_key, "observed_on": observed.isoformat(),
            "supplier": supplier, "source_type": "purchase_order",
            "source_dataset_id": _text(source_dataset_id) or None,
            "source_reference": po_id or None,
            "idempotency_key": hashlib.sha256(key.encode("utf-8")).hexdigest(),
        })
    return records

def compare_quote(item, unit, currency, quote_price, history, supplier=None,
                  minimum_records=MINIMUM_HISTORY_RECORDS, tolerance=DEFAULT_TOLERANCE,
                  source_type=None):
    """Compare a quote with sufficient compatible historical observations.

    Returns a dictionary with status high/fair/low/insufficient_data, the
    historical median, percentage difference and the exact evidence rows used.
    """
    item_key = _text(item).casefold()
    unit_key = _text(unit)
    currency_key = _text(currency).upper()
    source_key = _text(source_type).lower() or None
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
        row_source = _text(row.get("source_type")).lower() or "unspecified"
        if source_key and row_source != source_key:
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
            "source_type": row_source,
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
            "source_type": source_key or "all recorded sources",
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
        "source_type": source_key or "all recorded sources",
        "supplier": _text(supplier) or None,
        "quote_price": format(quote, "f"),
        "historical_median": format(reference, "f"),
        "difference_percent": format(difference * 100, ".2f"),
        "tolerance_percent": format(threshold * 100, "f"),
        "historical_record_count": len(compatible),
        "evidence": compatible,
    }



def build_price_trends(history, minimum_months=3, alert_threshold=Decimal("0.05")):
    """Aggregate compatible price observations into monthly medians and trends.

    Groups are isolated by item, exact unit, currency and evidence source type.
    Rising/falling alerts require at least three distinct months; shorter series
    remain informational.
    """
    from collections import defaultdict

    if not isinstance(history, (list, tuple)):
        raise TypeError("History must be a list of historical price records.")
    if not isinstance(minimum_months, int) or minimum_months < 3:
        raise ValueError("At least three months are required for trend alerts.")
    try:
        threshold = Decimal(str(alert_threshold))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError("Alert threshold must be between 0 and 1.") from exc
    if not threshold.is_finite() or threshold < 0 or threshold >= 1:
        raise ValueError("Alert threshold must be between 0 and 1.")

    grouped = defaultdict(lambda: defaultdict(list))
    for row in history:
        if not isinstance(row, dict):
            continue
        item = _text(row.get("item"))
        unit = _text(row.get("unit"))
        currency = _text(row.get("currency")).upper()
        amount = _price(row.get("price"))
        observed = _date(row.get("observed_on"))
        if not item or not unit or len(currency) != 3 or not currency.isalpha():
            continue
        if amount is None or observed is None:
            continue
        source_type = _text(row.get("source_type")).lower() or "unspecified"
        key = (item.casefold(), unit, currency, source_type)
        grouped[key][observed.strftime("%Y-%m")].append({
            "price": amount,
            "price_record_id": _text(row.get("price_record_id")) or None,
            "item": item,
            "unit": unit,
            "currency": currency,
            "observed_on": observed.isoformat(),
            "supplier": _text(row.get("supplier")) or None,
            "source_type": _text(row.get("source_type")) or "unspecified",
        })

    trends = []
    for (item_key, unit, currency, source_type), months in grouped.items():
        month_rows = []
        for month in sorted(months):
            observations = months[month]
            month_median = Decimal(str(median([entry["price"] for entry in observations])))
            month_rows.append({
                "month": month,
                "median_price": format(month_median, "f"),
                "observation_count": len(observations),
                "evidence": observations,
            })
        first = Decimal(month_rows[0]["median_price"])
        latest = Decimal(month_rows[-1]["median_price"])
        change = ((latest - first) / first * 100) if first > 0 else None
        if len(month_rows) < minimum_months:
            status = "limited_history"
        elif change is not None and change > threshold * 100:
            status = "rising"
        elif change is not None and change < -threshold * 100:
            status = "falling"
        else:
            status = "stable"
        trends.append({
            "item": month_rows[-1]["evidence"][-1]["item"],
            "item_key": item_key,
            "unit": unit,
            "currency": currency,
            "source_type": source_type,
            "status": status,
            "change_percent": format(change, ".2f") if change is not None else None,
            "month_count": len(month_rows),
            "observation_count": sum(row["observation_count"] for row in month_rows),
            "months": month_rows,
            "reason": (
                f"{len(month_rows)} monthly periods; "
                f"{format(change, '.2f')}% change from first to latest month."
                if status != "limited_history"
                else f"Only {len(month_rows)} monthly periods; at least {minimum_months} are needed for a trend alert."
            ),
        })
    return sorted(trends, key=lambda row: (row["item"].casefold(), row["unit"], row["currency"], row["source_type"]))
