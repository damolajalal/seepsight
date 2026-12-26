"""Evidence-based monitoring of explicitly configured procurement policy rules.

No default thresholds or assumed company policies are introduced. A rule is
evaluated only when its policy record, target field, operator, value and
applicable source evidence are present.
"""
from __future__ import annotations

import operator as _operator

import pandas as pd


_COLUMNS = [
    "policy_id", "policy_name", "po_id", "source_row", "field",
    "observed_value", "operator", "policy_value", "result", "evidence",
]

_OPERATORS = {
    "eq": lambda left, right: left == right,
    "equals": lambda left, right: left == right,
    "ne": lambda left, right: left != right,
    "not_equals": lambda left, right: left != right,
    "gt": lambda left, right: left > right,
    "greater_than": lambda left, right: left > right,
    "gte": lambda left, right: left >= right,
    "greater_than_or_equal": lambda left, right: left >= right,
    "lt": lambda left, right: left < right,
    "less_than": lambda left, right: left < right,
    "lte": lambda left, right: left <= right,
    "less_than_or_equal": lambda left, right: left <= right,
    "in": lambda left, right: left in right,
    "not_in": lambda left, right: left not in right,
    "contains": lambda left, right: right in left,
    "required": lambda left, right: pd.notna(left) and str(left).strip() != "",
}


def _text(value):
    if value is None or pd.isna(value):
        return ""
    return str(value).strip()


def _active(policy):
    value = _text(policy.get("active", "true")).casefold()
    return value not in {"false", "0", "no", "inactive", "disabled"}


def _coerce_pair(observed, expected, op_name):
    if op_name in {"gt", "greater_than", "gte", "greater_than_or_equal",
                   "lt", "less_than", "lte", "less_than_or_equal"}:
        left, right = pd.to_numeric(pd.Series([observed, expected]), errors="coerce")
        if pd.isna(left) or pd.isna(right):
            return None, None
        return float(left), float(right)
    if op_name in {"in", "not_in"}:
        values = [part.strip().casefold() for part in str(expected).split("|") if part.strip()]
        return _text(observed).casefold(), values
    if op_name == "contains":
        return _text(observed).casefold(), _text(expected).casefold()
    return _text(observed).casefold(), _text(expected).casefold()


def monitor_policies(policies: pd.DataFrame, records: pd.DataFrame) -> dict:
    """Evaluate explicit policy rules against purchase records.

    Policy schema: policy_id, policy_name, field, operator, value; optional
    active, effective_from, effective_to, applies_to. Records should contain
    po_id and any policy target fields. Failed comparisons are review candidates,
    not misconduct conclusions. Missing evidence is counted separately.
    """
    if not isinstance(policies, pd.DataFrame) or policies.empty:
        return {
            "summary": "No configured procurement policy records were supplied. No policy compliance conclusion can be made.",
            "table": pd.DataFrame(columns=_COLUMNS),
            "metrics": {"configured_rules": 0, "evaluated": 0, "violations": 0,
                        "insufficient_evidence": 0, "inactive_or_out_of_scope": 0},
        }
    if not isinstance(records, pd.DataFrame) or records.empty:
        return {
            "summary": "Policy rules are available, but no purchase records were supplied for evaluation.",
            "table": pd.DataFrame(columns=_COLUMNS),
            "metrics": {"configured_rules": len(policies), "evaluated": 0, "violations": 0,
                        "insufficient_evidence": 0, "inactive_or_out_of_scope": 0},
        }

    required = {"policy_id", "field", "operator", "value"}
    if not required.issubset(policies.columns):
        missing = ", ".join(sorted(required - set(policies.columns)))
        return {
            "summary": f"Policy evaluation is unavailable: policy records are missing required fields ({missing}).",
            "table": pd.DataFrame(columns=_COLUMNS),
            "metrics": {"configured_rules": len(policies), "evaluated": 0, "violations": 0,
                        "insufficient_evidence": len(policies), "inactive_or_out_of_scope": 0},
        }

    results = []
    insufficient = 0
    excluded = 0
    evaluated = 0
    for _, policy in policies.iterrows():
        if not _active(policy):
            excluded += 1
            continue
        field = _text(policy.get("field"))
        op_name = _text(policy.get("operator")).casefold()
        expected = policy.get("value")
        if not field or op_name not in _OPERATORS or pd.isna(expected):
            insufficient += 1
            continue
        scoped = records
        applies_to = _text(policy.get("applies_to")).casefold()
        if applies_to and applies_to not in {"po", "purchase_order", "purchase_orders", "order", "orders"}:
            excluded += 1
            continue
        if field not in scoped.columns:
            insufficient += len(scoped)
            continue

        date_field = "po_date" if "po_date" in scoped.columns else None
        effective_from = pd.to_datetime(policy.get("effective_from"), errors="coerce")
        effective_to = pd.to_datetime(policy.get("effective_to"), errors="coerce")
        if pd.notna(effective_from) or pd.notna(effective_to):
            if not date_field:
                insufficient += len(scoped)
                continue
            dates = pd.to_datetime(scoped[date_field], errors="coerce")
            applicable = dates.notna()
            if pd.notna(effective_from):
                applicable &= dates >= effective_from
            if pd.notna(effective_to):
                applicable &= dates <= effective_to
            insufficient += int((~dates.notna()).sum())
            scoped = scoped.loc[applicable]

        for idx, record in scoped.iterrows():
            observed = record.get(field)
            if op_name == "required":
                left, right = observed, expected
            else:
                if pd.isna(observed):
                    insufficient += 1
                    continue
                left, right = _coerce_pair(observed, expected, op_name)
                if left is None:
                    insufficient += 1
                    continue
            try:
                compliant = bool(_OPERATORS[op_name](left, right))
            except (TypeError, ValueError):
                insufficient += 1
                continue
            evaluated += 1
            if not compliant:
                results.append({
                    "policy_id": _text(policy.get("policy_id")),
                    "policy_name": _text(policy.get("policy_name")) or _text(policy.get("policy_id")),
                    "po_id": _text(record.get("po_id")),
                    "source_row": int(idx) if isinstance(idx, (int,)) else str(idx),
                    "field": field,
                    "observed_value": _text(observed),
                    "operator": op_name,
                    "policy_value": _text(expected),
                    "result": "Review required",
                    "evidence": "Recorded purchase value does not satisfy the explicitly configured policy rule. Verify policy ownership, effective dates, scope and source record before action.",
                })

    table = pd.DataFrame(results, columns=_COLUMNS)
    violations = len(table)
    summary = (
        f"Evaluated {evaluated} policy-record comparisons against {len(policies)} configured rules. "
        f"{violations} comparison(s) require review; {insufficient} comparison(s) lacked sufficient evidence; "
        f"{excluded} inactive or out-of-scope rule(s) were not evaluated. "
        "Review candidates are not findings of misconduct."
    )
    return {
        "summary": summary,
        "table": table,
        "metrics": {
            "configured_rules": int(len(policies)),
            "evaluated": int(evaluated),
            "violations": int(violations),
            "insufficient_evidence": int(insufficient),
            "inactive_or_out_of_scope": int(excluded),
        },
    }


def format_policy_monitor(result: dict) -> str:
    """Format a concise deterministic policy-monitor result for the agent."""
    return str(result.get("summary") or "Policy monitoring result unavailable.")
