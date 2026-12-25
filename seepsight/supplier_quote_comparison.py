"""Evidence-constrained comparison of supplier quotations for one sourcing request."""
from collections import defaultdict
from decimal import Decimal, InvalidOperation
import re

import pandas as pd


def _text(value):
    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass
    return str(value).strip()


def _money(value):
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return amount if amount.is_finite() and amount > 0 else None


def _valid_currency(value):
    code = _text(value).upper()
    return code if len(code) == 3 and code.isalpha() else ""


def compare_supplier_quotes(quotes, as_of_date=None, minimum_suppliers=2):
    """Compare bids only within exact requisition, item, spec, UOM and currency."""
    if not isinstance(quotes, pd.DataFrame):
        raise TypeError("quotes must be a pandas DataFrame.")
    if not isinstance(minimum_suppliers, int) or minimum_suppliers < 2:
        raise ValueError("minimum_suppliers must be at least 2.")
    if as_of_date is not None:
        try:
            as_of = pd.Timestamp(as_of_date).normalize()
            if pd.isna(as_of):
                raise ValueError
        except (TypeError, ValueError):
            raise ValueError("as_of_date must be a valid date.") from None
    else:
        as_of = None

    required = {"quote_id", "requisition_id", "product_id", "supplier_id",
                "quote_date", "quote_unit_price", "currency", "unit_of_measure"}
    missing = sorted(required - set(quotes.columns))
    if missing:
        return {
            "status": "insufficient_data", "comparisons": [],
            "excluded_rows": len(quotes), "insufficient_groups": [],
            "reason": "Required comparable-quote fields are missing: " + ", ".join(missing) + ".",
        }

    groups = defaultdict(list)
    excluded = 0
    for _, source in quotes.iterrows():
        row = source.to_dict()
        quote_id = _text(row.get("quote_id"))
        requisition = _text(row.get("requisition_id"))
        product_id = _text(row.get("product_id"))
        supplier_id = _text(row.get("supplier_id"))
        supplier = _text(row.get("supplier")) or supplier_id
        unit = _text(row.get("unit_of_measure"))
        currency = _valid_currency(row.get("currency"))
        price = _money(row.get("quote_unit_price"))
        quote_date = pd.to_datetime(row.get("quote_date"), errors="coerce")
        specification = _text(row.get("specification")) or _text(row.get("quality_grade"))
        quote_status = _text(row.get("quote_status")).casefold()
        if quote_status in {"withdrawn", "cancelled", "canceled", "declined", "rejected", "void", "expired"}:
            excluded += 1
            continue
        if not all((quote_id, requisition, product_id, supplier_id, unit, currency, supplier)):
            excluded += 1
            continue
        if price is None or pd.isna(quote_date):
            excluded += 1
            continue
        valid_until = row.get("quote_valid_until")
        if valid_until is None:
            valid_until = row.get("valid_until")
        if valid_until is not None and _text(valid_until):
            expiry = pd.to_datetime(valid_until, errors="coerce")
            if pd.isna(expiry) or (as_of is not None and expiry.normalize() < as_of):
                excluded += 1
                continue
        elif as_of is not None and quote_date.normalize() > as_of:
            excluded += 1
            continue
        key = (requisition.casefold(), product_id.casefold(),
               specification.casefold(), unit.casefold(), currency)
        groups[key].append({
            "quote_id": quote_id, "requisition_id": requisition,
            "product_id": product_id, "product": _text(row.get("product")) or product_id,
            "specification": specification or None, "supplier_id": supplier_id,
            "supplier": supplier, "unit_of_measure": unit, "currency": currency,
            "unit_price": price, "quote_date": quote_date.strftime("%Y-%m-%d"),
            "valid_until": _text(valid_until) or None,
        })

    comparisons, insufficient = [], []
    for key, rows in groups.items():
        by_supplier = defaultdict(list)
        for row in rows:
            by_supplier[row["supplier_id"]].append(row)
        # Multiple bids from one supplier in a single requisition/item group
        # are ambiguous unless the source has already selected one bid.
        if any(len(bids) != 1 for bids in by_supplier.values()):
            insufficient.append({
                "requisition_id": rows[0]["requisition_id"],
                "product_id": rows[0]["product_id"],
                "reason": "Multiple quote records from one supplier make the bid selection ambiguous.",
            })
            continue
        if len(by_supplier) < minimum_suppliers:
            insufficient.append({
                "requisition_id": rows[0]["requisition_id"],
                "product_id": rows[0]["product_id"],
                "reason": f"At least {minimum_suppliers} distinct suppliers are required; {len(by_supplier)} qualify.",
            })
            continue
        ordered = sorted((bids[0] for bids in by_supplier.values()),
                         key=lambda row: (row["unit_price"], row["supplier_id"].casefold()))
        lowest, highest = ordered[0]["unit_price"], ordered[-1]["unit_price"]
        spread = ((highest - lowest) / lowest * Decimal("100")) if lowest > 0 else Decimal("0")
        comparisons.append({
            "requisition_id": rows[0]["requisition_id"],
            "product_id": rows[0]["product_id"], "product": rows[0]["product"],
            "specification": rows[0]["specification"],
            "unit_of_measure": rows[0]["unit_of_measure"],
            "currency": rows[0]["currency"],
            "supplier_count": len(ordered),
            "lowest_quote": format(lowest, "f"),
            "highest_quote": format(highest, "f"),
            "spread_percent_from_lowest": format(spread, ".2f"),
            "preferred_price_candidate": ordered[0]["supplier"],
            "quotes": [{
                "quote_id": row["quote_id"], "supplier_id": row["supplier_id"],
                "supplier": row["supplier"], "unit_price": format(row["unit_price"], "f"),
                "quote_date": row["quote_date"], "valid_until": row["valid_until"],
            } for row in ordered],
            "interpretation": "Lowest recorded comparable quote is a candidate for evaluation, not an award recommendation. Review quality, delivery, terms, capacity and policy before selection.",
        })
    comparisons.sort(key=lambda row: (row["requisition_id"], row["product_id"]))
    return {
        "status": "success" if comparisons else "insufficient_data",
        "comparisons": comparisons, "comparison_count": len(comparisons),
        "excluded_rows": excluded, "insufficient_groups": insufficient,
        "comparison_basis": "exact requisition, product ID, specification when supplied, unit of measure and currency",
        "limitations": [
            "No foreign-exchange conversion or unit conversion is performed.",
            "Product descriptions alone are not treated as proof of equivalent specifications.",
            "The lowest quote is not automatically the best-value or compliant bid.",
            "Delivery terms, quality, capacity, taxes and contractual conditions require separate review.",
        ],
    }


def format_supplier_quote_comparison(result):
    if not isinstance(result, dict) or result.get("status") != "success":
        if isinstance(result, dict) and result.get("reason"):
            return "Supplier quote comparison is inconclusive. " + result["reason"]
        details = (result or {}).get("insufficient_groups", []) if isinstance(result, dict) else []
        reasons = " ".join(dict.fromkeys(row.get("reason", "") for row in details if row.get("reason")))
        return "Supplier quote comparison is inconclusive: at least two distinct suppliers with complete, compatible quotation evidence are required. " + reasons
    lines = [
        "## Supplier quote comparison",
        f"- Comparable requisition/item groups: {result['comparison_count']}.",
        f"- Excluded incomplete or invalid quote rows: {result['excluded_rows']}.",
        "- Comparison uses exact requisition, product ID, specification when supplied, unit and currency.",
    ]
    for group in result["comparisons"][:25]:
        lines.append(
            f"- **{group['product']}** · requisition {group['requisition_id']} · "
            f"{group['unit_of_measure']} · {group['currency']}: "
            f"{group['supplier_count']} suppliers; lowest {group['lowest_quote']}, "
            f"highest {group['highest_quote']} ({group['spread_percent_from_lowest']}% spread from lowest)."
        )
        for quote in group["quotes"]:
            lines.append(
                f"  - {quote['supplier']} ({quote['quote_id']}): {quote['unit_price']} "
                f"on {quote['quote_date']}."
            )
        lines.append("  " + group["interpretation"])
    lines.append(
        "No currency or unit conversion was applied. The lowest price is not automatically "
        "the best-value bid; assess specification, quality, delivery, taxes, capacity and terms. "
        "No supplier was contacted and no purchase was awarded."
    )
    return "\n".join(lines)
