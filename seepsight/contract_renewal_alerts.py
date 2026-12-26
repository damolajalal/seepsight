"""Contract renewal alerts based only on explicit company notice settings."""
from __future__ import annotations

import pandas as pd


_COLUMNS = [
    "contract_id", "supplier", "contract_end_date", "days_remaining",
    "notice_basis", "alert_status", "evidence",
]


def monitor_contract_renewals(contracts: pd.DataFrame, as_of=None) -> dict:
    """Find contracts inside a configured renewal window; never assume a default."""
    empty_metrics = {
        "contracts_reviewed": 0, "renewal_alerts": 0, "expired": 0,
        "unconfigured_notice": 0, "insufficient_dates": 0,
        "ambiguous_contracts": 0,
    }
    if not isinstance(contracts, pd.DataFrame) or contracts.empty:
        return {
            "summary": "No company contract register is available for renewal monitoring.",
            "table": pd.DataFrame(columns=_COLUMNS),
            "metrics": empty_metrics,
        }
    if not {"contract_id", "contract_end_date"}.issubset(contracts.columns):
        return {
            "summary": "Renewal monitoring is inconclusive: contract_id and contract_end_date are required.",
            "table": pd.DataFrame(columns=_COLUMNS),
            "metrics": {**empty_metrics, "insufficient_dates": len(contracts)},
        }

    today = pd.Timestamp(as_of).normalize() if as_of is not None else pd.Timestamp.today().normalize()
    work = contracts.copy()
    work["_key"] = work["contract_id"].astype("string").str.strip().str.casefold()
    work = work[work["_key"].notna() & work["_key"].ne("")]
    rows = []
    metrics = {**empty_metrics, "contracts_reviewed": int(work["_key"].nunique())}
    for key, group in work.groupby("_key", sort=False):
        ids = group["contract_id"].dropna().astype(str).str.strip().unique()
        ends = pd.to_datetime(group["contract_end_date"], errors="coerce").dropna().unique()
        suppliers = (
            group["supplier"].dropna().astype(str).str.strip().unique()
            if "supplier" in group.columns else []
        )
        notice_dates = (
            pd.to_datetime(group["renewal_notice_date"], errors="coerce").dropna().unique()
            if "renewal_notice_date" in group.columns else []
        )
        notice_days = (
            pd.to_numeric(group["renewal_notice_days"], errors="coerce").dropna().unique()
            if "renewal_notice_days" in group.columns else []
        )
        if len(ends) > 1 or len(suppliers) > 1 or len(notice_dates) > 1 or len(notice_days) > 1:
            metrics["ambiguous_contracts"] += 1
            continue
        if not len(ends):
            metrics["insufficient_dates"] += 1
            continue
        end = pd.Timestamp(ends[0]).normalize()
        remaining = int((end - today).days)
        if remaining < 0:
            metrics["expired"] += 1
            continue
        if len(notice_dates):
            notice = pd.Timestamp(notice_dates[0]).normalize()
            basis = f"Configured notice date {notice.date()}"
            in_window = today >= notice
        elif len(notice_days):
            days = float(notice_days[0])
            if days < 0:
                metrics["unconfigured_notice"] += 1
                continue
            notice = end - pd.Timedelta(days=days)
            basis = f"Configured notice period {days:g} days"
            in_window = today >= notice
        else:
            metrics["unconfigured_notice"] += 1
            continue
        if in_window:
            metrics["renewal_alerts"] += 1
            rows.append({
                "contract_id": str(ids[0]) if len(ids) else str(key),
                "supplier": str(suppliers[0]) if len(suppliers) == 1 else "",
                "contract_end_date": str(end.date()),
                "days_remaining": remaining,
                "notice_basis": basis,
                "alert_status": "Renewal action window open",
                "evidence": "Alert is based on the contract's recorded renewal notice setting. Confirm current terms, amendments and renewal decision owner.",
            })

    table = pd.DataFrame(rows, columns=_COLUMNS)
    summary = (
        f"Reviewed {metrics['contracts_reviewed']} unique contracts: "
        f"{metrics['renewal_alerts']} are inside their explicitly configured renewal window, "
        f"{metrics['expired']} are already expired, "
        f"{metrics['unconfigured_notice']} have no usable notice setting, "
        f"{metrics['insufficient_dates']} lack an end date and "
        f"{metrics['ambiguous_contracts']} have conflicting register records. "
        "No default renewal notice period is assumed; alerts do not renew or amend contracts."
    )
    return {"summary": summary, "table": table, "metrics": metrics}


def format_renewal_alerts(result: dict) -> str:
    return str(result.get("summary") or "Contract renewal monitoring result unavailable.")
