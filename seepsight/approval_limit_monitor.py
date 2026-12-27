"""Approval authority checks against an explicitly configured approval matrix."""
from __future__ import annotations

import pandas as pd


_COLUMNS = [
    "po_id", "approval_level", "approver", "amount", "currency",
    "configured_limit", "result", "evidence",
]


def _norm(value):
    if value is None or pd.isna(value):
        return ""
    return str(value).strip().casefold()


def monitor_approval_limits(approvals: pd.DataFrame, orders: pd.DataFrame,
                            limits: pd.DataFrame) -> dict:
    """Compare each recorded approval step with a matching configured authority.

    Limits schema requires approval_level (or approver/role), max_amount and
    currency. Orders require po_id, amount and currency. Approval events require
    po_id and a matching approval_level or approver field. Missing or ambiguous
    mappings are insufficient evidence, never automatic violations.
    """
    metrics = {
        "approval_steps": 0, "evaluated": 0, "over_limit": 0,
        "insufficient_evidence": 0, "ambiguous_authority": 0,
    }
    if not isinstance(limits, pd.DataFrame) or limits.empty:
        return {
            "summary": "No configured approval authority matrix is available. Approval limits cannot be assessed.",
            "table": pd.DataFrame(columns=_COLUMNS), "metrics": metrics,
        }
    if not isinstance(approvals, pd.DataFrame) or approvals.empty or not isinstance(orders, pd.DataFrame) or orders.empty:
        return {
            "summary": "Approval limits are configured, but approval events and purchase-order values are both required.",
            "table": pd.DataFrame(columns=_COLUMNS),
            "metrics": {**metrics, "insufficient_evidence": 1},
        }

    level_col = next((c for c in ("approval_level", "approver", "role") if c in limits.columns), None)
    approval_col = next((c for c in ("approval_level", "approver", "role") if c in approvals.columns), None)
    if not level_col or not approval_col or not {"max_amount", "currency"}.issubset(limits.columns):
        return {
            "summary": "Approval matrix schema is incomplete: an authority identifier, max_amount and currency are required, alongside a matching approval-event identifier.",
            "table": pd.DataFrame(columns=_COLUMNS),
            "metrics": {**metrics, "insufficient_evidence": len(approvals)},
        }
    if not {"po_id", "amount", "currency"}.issubset(orders.columns) or "po_id" not in approvals.columns:
        return {
            "summary": "Approval-limit evaluation requires PO ID, amount and currency on orders, plus PO ID on approval events.",
            "table": pd.DataFrame(columns=_COLUMNS),
            "metrics": {**metrics, "insufficient_evidence": len(approvals)},
        }

    matrix = limits.copy().drop_duplicates().reset_index(drop=True)
    matrix["_authority"] = matrix[level_col].map(_norm)
    matrix["_currency"] = matrix["currency"].map(_norm)
    matrix["_limit"] = pd.to_numeric(matrix["max_amount"], errors="coerce")
    orders_work = orders.copy()
    orders_work["_po"] = orders_work["po_id"].map(_norm)
    orders_work["_currency"] = orders_work["currency"].map(_norm)
    orders_work["_amount"] = pd.to_numeric(orders_work["amount"], errors="coerce")
    # A PO ID must resolve to one unambiguous amount/currency pair.
    po_values = {}
    for key, group in orders_work.groupby("_po", sort=False):
        pairs = group[["_amount", "_currency"]].drop_duplicates()
        po_values[key] = pairs.iloc[0].to_dict() if len(pairs) == 1 and key else None

    results = []
    metrics["approval_steps"] = int(len(approvals))
    for _, event in approvals.iterrows():
        po_key = _norm(event.get("po_id"))
        authority = _norm(event.get(approval_col))
        po = po_values.get(po_key)
        if (
            not po
            or not authority
            or pd.isna(po.get("_amount"))
            or not po.get("_currency")
            or float(po.get("_amount")) < 0
            or float(po.get("_amount")) == float("inf")
            or float(po.get("_amount")) == float("-inf")
        ):
            metrics["insufficient_evidence"] += 1
            continue
        matches = matrix[
            matrix["_authority"].eq(authority)
            & matrix["_currency"].eq(po["_currency"])
            & matrix["_limit"].notna()
            & matrix["_limit"].ge(0)
            & matrix["_limit"].lt(float("inf"))
        ]
        if len(matches) != 1:
            if len(matches) > 1:
                metrics["ambiguous_authority"] += 1
            else:
                metrics["insufficient_evidence"] += 1
            continue
        limit = float(matches.iloc[0]["_limit"])
        amount = float(po["_amount"])
        metrics["evaluated"] += 1
        if amount > limit:
            metrics["over_limit"] += 1
            results.append({
                "po_id": str(event.get("po_id", "")),
                "approval_level": str(event.get(approval_col, "")),
                "approver": str(event.get("approver", "")),
                "amount": amount,
                "currency": str(event.get("currency")) if pd.notna(event.get("currency")) else str(po["_currency"]),
                "configured_limit": limit,
                "result": "Review required",
                "evidence": "PO amount exceeds the uniquely matched configured authority limit in the same currency. Confirm delegation, exception approvals and source records before action.",
            })

    table = pd.DataFrame(results, columns=_COLUMNS)
    summary = (
        f"Reviewed {metrics['approval_steps']} approval steps: {metrics['evaluated']} were compared "
        f"with a unique authority limit, {metrics['over_limit']} exceed that configured limit, "
        f"{metrics['insufficient_evidence']} lacked matching evidence and "
        f"{metrics['ambiguous_authority']} had ambiguous authority mappings. "
        "An over-limit comparison is a review candidate, not proof of an unauthorised purchase."
    )
    return {"summary": summary, "table": table, "metrics": metrics}


def format_approval_limit_monitor(result: dict) -> str:
    return str(result.get("summary") or "Approval limit monitoring result unavailable.")
