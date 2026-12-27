"""Evidence-gated purchase splitting review.

This detector identifies clusters of related orders only when an explicit
approval threshold, comparable currency, date and supplier context exist.
A cluster is a review signal, not proof of intent to evade controls.
"""
from collections import defaultdict
from decimal import Decimal, InvalidOperation
import pandas as pd


def _text(value):
    if value is None:
        return ""
    try:
        if pd.isna(value): return ""
    except (TypeError, ValueError):
        pass
    return str(value).strip()


def _decimal(value):
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return amount if amount.is_finite() and amount > 0 else None


def detect_purchase_splitting(
    purchase_orders,
    *,
    window_days=7,
    proximity_ratio=Decimal("0.8"),
    minimum_orders=2,
):
    if not isinstance(purchase_orders, pd.DataFrame):
        raise TypeError("purchase_orders must be a DataFrame.")
    if not isinstance(window_days, int) or window_days < 1 or window_days > 90:
        raise ValueError("window_days must be an integer from 1 to 90.")
    try:
        proximity_ratio = Decimal(str(proximity_ratio))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError("proximity_ratio must be between 0 and 1.") from exc
    if not proximity_ratio.is_finite() or proximity_ratio <= 0 or proximity_ratio >= 1:
        raise ValueError("proximity_ratio must be greater than 0 and less than 1.")
    if not isinstance(minimum_orders, int) or minimum_orders < 2:
        raise ValueError("minimum_orders must be at least 2.")

    required = {"po_id", "po_date", "supplier_id", "currency"}
    amount_col = next((c for c in ("po_total_amount", "po_total", "total_amount", "order_value") if c in purchase_orders.columns), None)
    threshold_col = next((c for c in ("approval_limit", "approval_threshold", "delegation_limit") if c in purchase_orders.columns), None)
    empty = pd.DataFrame(columns=[
        "supplier_id", "supplier", "currency", "period_start", "period_end",
        "order_count", "po_ids", "amounts", "approval_threshold",
        "aggregate_amount", "evidence", "review_reason",
    ])
    if purchase_orders.empty or not required.issubset(purchase_orders.columns) or not amount_col or not threshold_col:
        return {"status":"insufficient_data","candidates":empty,"candidate_count":0,
                "insufficient_reasons":["Purchase orders require PO ID, date, supplier ID, currency, order amount and an explicit approval threshold."]}
    work = []
    unresolved = []
    for idx, row in purchase_orders.iterrows():
        po_id, sid = _text(row.get("po_id")), _text(row.get("supplier_id"))
        currency = _text(row.get("currency")).upper()
        date = pd.to_datetime(row.get("po_date"), errors="coerce")
        amount, threshold = _decimal(row.get(amount_col)), _decimal(row.get(threshold_col))
        if not po_id or not sid or len(currency) != 3 or not currency.isalpha() or pd.isna(date) or amount is None or threshold is None:
            unresolved.append(f"Source row {idx}: missing or invalid PO ID, supplier ID, date, currency, amount or explicit approval threshold.")
            continue
        if amount >= threshold:
            continue
        if amount < threshold * proximity_ratio:
            continue
        category = next((_text(row.get(c)) for c in ("category", "commodity", "product_id", "product") if _text(row.get(c))), "").casefold()
        department = next((_text(row.get(c)) for c in ("department", "cost_centre", "cost_center") if _text(row.get(c))), "").casefold()
        work.append({
            "po_id":po_id,"supplier_id":sid,"supplier":_text(row.get("supplier")) or sid,
            "currency":currency,"date":date.normalize(),"amount":amount,"threshold":threshold,
            "category":category,"department":department,"source_row":str(idx),
        })

    # Group by supplier, currency, explicit threshold, category and department.
    # Missing category/department is kept as a single explicit unknown bucket,
    # not guessed from descriptions or names.
    buckets = defaultdict(list)
    for row in work:
        key=(row["supplier_id"],row["currency"],row["threshold"],row["category"],row["department"])
        buckets[key].append(row)
    candidates=[]
    for key, rows in buckets.items():
        rows.sort(key=lambda x:(x["date"],x["po_id"]))
        start = 0
        while start < len(rows):
            cluster = [
                row for row in rows[start:]
                if (row["date"] - rows[start]["date"]).days <= window_days
            ]
            ids = [row["po_id"] for row in cluster]
            # A repeated PO identifier makes the candidate ambiguous. Do not
            # count duplicate source rows as separate purchasing decisions.
            if len(cluster) >= minimum_orders and len(set(ids)) == len(ids):
                total = sum((row["amount"] for row in cluster), Decimal("0"))
                threshold = cluster[0]["threshold"]
                if total >= threshold:
                    candidates.append({
                        "supplier_id": key[0], "supplier": cluster[0]["supplier"],
                        "currency": key[1],
                        "period_start": cluster[0]["date"].date().isoformat(),
                        "period_end": cluster[-1]["date"].date().isoformat(),
                        "order_count": len(cluster), "po_ids": ids,
                        "amounts": [format(row["amount"], "f") for row in cluster],
                        "approval_threshold": format(threshold, "f"),
                        "aggregate_amount": format(total, "f"),
                        "evidence": "Each listed PO is below the recorded approval threshold; combined comparable value meets or exceeds that threshold.",
                        "review_reason": "Related purchases from the same supplier fall within the review window and collectively cross the explicit approval threshold.",
                    })
                    # Consume this non-overlapping cluster, then look for a
                    # separate cluster later in the same supplier/context bucket.
                    start += len(cluster)
                    continue
            start += 1
    frame=pd.DataFrame(candidates,columns=empty.columns)
    return {"status":"success" if not frame.empty else ("insufficient_data" if unresolved else "no_supported_exceptions"),
            "candidates":frame,"candidate_count":len(frame),"insufficient_reasons":unresolved,
            "limitations":[
                "This is a control-review signal, not proof of deliberate purchase splitting.",
                "Only explicit approval thresholds and exact supplier IDs are used.",
                "Category and department are not inferred when absent.",
                "No financial loss or savings is estimated; aggregated order value is not exposure.",
                "Review requisition history, business need, approvals, contract terms and timing before conclusions.",
            ]}


def format_purchase_splitting(result):
    if not isinstance(result,dict): return "Purchase-splitting review is unavailable."
    frame=result.get("candidates")
    if not isinstance(frame,pd.DataFrame) or frame.empty:
        message="Purchase-splitting review is inconclusive." if result.get("status")=="insufficient_data" else "No purchase-splitting cluster is supported by the available explicit approval evidence."
    else:
        lines=["## Purchase-splitting review candidates",f"- Review clusters: {len(frame)}."]
        for _,row in frame.head(30).iterrows():
            lines.append(f"- Supplier {row['supplier']} ({row['supplier_id']}), {row['currency']}: {row['order_count']} POs ({', '.join(row['po_ids'])}) between {row['period_start']} and {row['period_end']}; combined order value {row['aggregate_amount']} against explicit approval threshold {row['approval_threshold']}.")
            lines.append(f"  Evidence: {row['evidence']} Review reason: {row['review_reason']}")
        message="\n".join(lines)
    unresolved=result.get("insufficient_reasons") or []
    if unresolved: message+="\n\nUnresolved records: "+" ".join(unresolved[:8])
    limits=result.get("limitations") or []
    if limits: message+="\n\nLimitations: "+" ".join(limits)
    return message
