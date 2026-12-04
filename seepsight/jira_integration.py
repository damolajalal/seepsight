"""Secure Seepsight-to-Jira integration through the Cloudflare Worker.

Only the authenticated company owner can issue pairing codes or sync findings.
Bootstrap and short-lived Hub credentials are used server-side and are never
shown to users, persisted in Firestore, or written to source control.
"""

import math
from datetime import date, datetime

import pandas as pd
import requests
import streamlit as st

from seepsight import workspace

TIMEOUT_SECONDS = 15
MAX_SYNC_FINDINGS = 100


class JiraIntegrationError(RuntimeError):
    """A safe, user-displayable integration error."""


def _configuration():
    try:
        config = st.secrets["cloudflare"]
        base_url = str(config["base_url"]).strip().rstrip("/")
        bootstrap_token = str(config["bootstrap_token"]).strip()
    except Exception as exc:
        raise JiraIntegrationError(
            "The Cloudflare connection is not configured in Streamlit Secrets. "
            "Ask the app owner to check the [cloudflare] settings."
        ) from exc

    if not base_url.startswith("https://") or not bootstrap_token:
        raise JiraIntegrationError("The Cloudflare connection settings are incomplete.")
    return base_url, bootstrap_token


def _request(method, path, *, base_url, headers=None, payload=None):
    try:
        response = requests.request(
            method,
            f"{base_url}{path}",
            headers=headers or {},
            json=payload,
            timeout=TIMEOUT_SECONDS,
        )
    except requests.RequestException as exc:
        raise JiraIntegrationError(
            "The Seepsight Jira service could not be reached. Please try again."
        ) from exc

    try:
        data = response.json()
    except ValueError as exc:
        raise JiraIntegrationError(
            "The Seepsight Jira service returned an unreadable response."
        ) from exc

    if not response.ok:
        message = data.get("error") if isinstance(data, dict) else None
        raise JiraIntegrationError(
            str(message or f"The Jira service returned HTTP {response.status_code}.")
        )
    if not isinstance(data, dict):
        raise JiraIntegrationError("The Jira service returned an unexpected response.")
    return data


def _provision(account):
    """Obtain an ephemeral 15-minute Hub credential for this company."""
    base_url, bootstrap_token = _configuration()
    company_id = str(account.get("company_id") or "").strip()
    company_name = str(account.get("company_name") or "").strip()
    if not company_id or not company_name:
        raise JiraIntegrationError("Your authenticated company identity could not be verified.")

    data = _request(
        "POST",
        "/api/v1/admin/tenants",
        base_url=base_url,
        headers={"Authorization": f"Bearer {bootstrap_token}"},
        payload={
            "display_name": company_name,
            "external_company_id": company_id,
        },
    )
    tenant_id = data.get("tenant_id")
    secret = data.get("hub_ingestion_secret")
    if not isinstance(tenant_id, str) or not tenant_id or not isinstance(secret, str) or len(secret) < 32:
        raise JiraIntegrationError("The Jira service did not issue valid temporary workspace credentials.")
    return base_url, tenant_id, secret


def _hub_headers(tenant_id, secret):
    return {
        "Authorization": f"Bearer {secret}",
        "X-SeepSight-Tenant": tenant_id,
    }


def _safe_text(value, limit=180):
    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass
    return str(value).strip()[:limit]


def _safe_number(value):
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(number):
        return None
    return int(number) if number.is_integer() else round(number, 2)


def _safe_date(value):
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    text = str(value).strip()
    return text[:40] if text and text.lower() != "nat" else None


def _safe_list(value, limit):
    if isinstance(value, (list, tuple, set)):
        items = value
    elif value is None:
        items = []
    else:
        try:
            if pd.isna(value):
                return []
        except (TypeError, ValueError):
            pass
        items = [part.strip() for part in str(value).split(",")]
    output = []
    for item in items:
        text = _safe_text(item, 120)
        if text and text not in output:
            output.append(text)
        if len(output) >= limit:
            break
    return output


def _finding_payload(frame, currency):
    if not isinstance(frame, pd.DataFrame):
        raise JiraIntegrationError("The active analysis has no findings table.")

    ranked = frame.copy()
    severity_rank = {"high": 3, "medium": 2, "low": 1}
    ranked["_priority"] = ranked.get("severity", pd.Series(index=ranked.index, dtype=object)).map(
        lambda value: severity_rank.get(_safe_text(value).lower(), 0)
    )
    ranked["_exposure"] = ranked.get("leakage", pd.Series(index=ranked.index, dtype=float)).map(
        lambda value: _safe_number(value) or 0
    )
    ranked = ranked.sort_values(["_priority", "_exposure"], ascending=False).head(MAX_SYNC_FINDINGS)

    findings = []
    for _, row in ranked.iterrows():
        findings.append({
            "finding_id": _safe_text(row.get("finding_id"), 100),
            "finding_type": _safe_text(row.get("finding_type"), 180),
            "entity": _safe_text(row.get("entity"), 180),
            "severity": _safe_text(row.get("severity"), 30),
            "affected_orders": _safe_number(row.get("affected_orders")),
            "leakage": _safe_number(row.get("leakage")),
            "orders_held": _safe_number(row.get("orders_held")),
            "currency": _safe_text(currency, 12),
            "first_seen": _safe_date(row.get("first_seen")),
            "last_seen": _safe_date(row.get("last_seen")),
            "po_ids": _safe_list(row.get("po_ids"), 20),
            "supplier_count": _safe_number(row.get("supplier_count")),
            "supplier_names": _safe_list(row.get("supplier_names"), 10),
            "evidence": _safe_text(row.get("evidence"), 900),
        })

    missing_ids = [item for item in findings if not item["finding_id"] or not item["finding_type"]]
    if missing_ids:
        raise JiraIntegrationError(
            "Some findings are missing their stable ID or issue type. Nothing was synced."
        )
    return findings


def issue_pairing_code(account):
    base_url, tenant_id, secret = _provision(account)
    data = _request(
        "POST",
        "/api/v1/hub/pairing-codes",
        base_url=base_url,
        headers=_hub_headers(tenant_id, secret),
        payload={},
    )
    code = data.get("pairing_code")
    if not isinstance(code, str) or len(code) < 24:
        raise JiraIntegrationError("The Jira service did not return a valid pairing code.")
    return code, data.get("expires_at")


def connection_status(account):
    base_url, tenant_id, secret = _provision(account)
    return _request(
        "GET",
        "/api/v1/hub/status",
        base_url=base_url,
        headers=_hub_headers(tenant_id, secret),
    )


def sync_latest_analysis(account):
    company_id = str(account.get("company_id") or "").strip()
    pack = workspace.current(allow_empty=True)
    if not isinstance(pack, dict):
        raise JiraIntegrationError("Connect and save a procurement analysis before syncing to Jira.")
    if pack.get("company_id") != company_id or pack.get("session_only"):
        raise JiraIntegrationError("Only a saved analysis belonging to your signed-in company can be synced.")
    analysis_id = _safe_text(pack.get("analysis_id"), 160)
    if not analysis_id:
        raise JiraIntegrationError("The active analysis has no saved analysis ID. Save it before syncing.")

    findings = _finding_payload(pack.get("findings"), pack.get("cur", "NGN"))
    base_url, tenant_id, secret = _provision(account)
    result = _request(
        "POST",
        "/api/v1/hub/findings",
        base_url=base_url,
        headers=_hub_headers(tenant_id, secret),
        payload={
            "analysis_id": analysis_id,
            "results_status": "complete",
            "findings": findings,
        },
    )
    return result, len(pack.get("findings", [])), len(findings)


def render():
    account = st.session_state.get("seepsight_auth")
    account = account if isinstance(account, dict) else {}

    if account.get("role") != "owner":
        st.info("Only the company owner can connect Jira or share procurement findings.")
        return

    st.caption(
        "Connect your company's Jira workspace to Seepsight. The connection uses "
        "short-lived server-side credentials and a one-time pairing code."
    )

    st.markdown("### Jira account pairing")
    st.write(
        "Generate a one-time code here, then enter it in the Seepsight connection "
        "screen inside Jira. Each Jira user pairs their own account."
    )

    if st.button("Generate Jira pairing code", key="jira_generate_pairing"):
        try:
            with st.spinner("Generating a secure one-time pairing code..."):
                code, expires_at = issue_pairing_code(account)
            st.session_state["jira_pairing_code"] = code
            st.session_state["jira_pairing_expiry"] = expires_at or ""
            st.success("Pairing code generated. It can be used once and expires after 10 minutes.")
        except JiraIntegrationError as exc:
            st.error(str(exc))

    code = st.session_state.get("jira_pairing_code")
    if code:
        st.code(code, language=None)
        expiry = st.session_state.get("jira_pairing_expiry")
        if expiry:
            st.caption(f"Expires at: {expiry}")
        if st.button("Hide pairing code", key="jira_hide_pairing"):
            st.session_state.pop("jira_pairing_code", None)
            st.session_state.pop("jira_pairing_expiry", None)
            st.rerun()

    if st.button("Check Jira connection status", key="jira_check_status"):
        try:
            with st.spinner("Checking the company-scoped Jira connection..."):
                status = connection_status(account)
            st.success(
                f"Linked Jira accounts: {int(status.get('linked_jira_accounts') or 0)} · "
                f"Findings in latest sync: {int(status.get('finding_count') or 0)}"
            )
            if status.get("latest_sync_at"):
                st.caption(f"Last sync: {status['latest_sync_at']}")
            else:
                st.caption("No procurement findings have been synced yet.")
        except JiraIntegrationError as exc:
            st.error(str(exc))

    st.divider()
    st.markdown("### Share the latest procurement analysis")
    st.warning(
        "This sends up to 100 prioritised finding summaries to the Jira service. "
        "It does not send raw uploaded files, complete purchase-order tables, invoices, "
        "receipts, or source datasets. Potential exposure remains an indicator, not a confirmed loss."
    )

    approved = st.checkbox(
        "I authorise Seepsight to share the latest saved company finding summaries with our linked Jira workspace.",
        key="jira_sync_consent",
    )
    if st.button(
        "Sync latest analysis to Jira",
        disabled=not approved,
        key="jira_sync_latest",
    ):
        try:
            with st.spinner("Preparing and securely syncing the latest saved findings..."):
                result, total, sent = sync_latest_analysis(account)
            st.success(
                f"Sync accepted. {int(result.get('finding_count') or sent)} finding(s) "
                f"sent from analysis {result.get('analysis_id', '')}."
            )
            if total > sent:
                st.info(
                    f"This analysis contains {total:,} findings. The current secure service "
                    f"accepts up to {MAX_SYNC_FINDINGS} per sync, so {sent:,} prioritised findings were shared."
                )
        except JiraIntegrationError as exc:
            st.error(str(exc))
