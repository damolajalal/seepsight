"""Company integrations for connecting Seepsight to Jira through Cloudflare Free."""

from datetime import date, datetime
from urllib.parse import urlsplit

import json

import pandas as pd
import requests
import streamlit as st

from seepsight import company_store, ui, workspace

ui.page_header(
    "Integrations",
    "Connect your company's Seepsight findings to Jira using the Cloudflare Free backend.",
)

account = st.session_state.get("seepsight_auth", {})
account = account if isinstance(account, dict) else {}
uid = account.get("uid")

st.markdown("### Jira")
st.write(
    "Link this company's Seepsight workspace to Jira. Only saved, completed, "
    "allowlisted findings are sent to the Cloudflare integration service."
)

if not isinstance(uid, str) or not uid:
    st.info("Only a verified company owner or administrator can connect Jira.")
    st.stop()

# Resolve membership from the existing server-side company records. Do not
# trust a company ID or role supplied by a browser control.
try:
    membership = company_store.get_company_for_user(uid)
except Exception:
    st.error("Your company membership could not be verified. Please sign in again.")
    st.stop()

if membership.get("role") not in {"owner", "admin"}:
    st.info("Only a verified company owner or administrator can connect Jira.")
    st.stop()

company_id = membership["company_id"]
company_name = membership["company_name"]
cloudflare = st.secrets.get("cloudflare", {})
api_base_url = str(cloudflare.get("base_url", "") or "").strip().rstrip("/")
bootstrap_token = str(cloudflare.get("bootstrap_token", "") or "").strip()

if not api_base_url or not bootstrap_token:
    st.warning(
        "Cloudflare deployment settings are not configured yet. This page will "
        "be ready after the Worker is deployed and its server-side secrets are added."
    )
    st.code(
        '[cloudflare]\n'
        'base_url = "https://YOUR-WORKER.YOUR-SUBDOMAIN.workers.dev"\n'
        'bootstrap_token = "THE-BOOTSTRAP-TOKEN-SET-ON-THE-WORKER"'
    )
    st.stop()

parsed_worker_url = urlsplit(api_base_url)
if (
    parsed_worker_url.scheme != "https"
    or not parsed_worker_url.hostname
    or not parsed_worker_url.hostname.endswith(".workers.dev")
    or parsed_worker_url.username
    or parsed_worker_url.password
    or parsed_worker_url.port
    or parsed_worker_url.path not in {"", "/"}
    or parsed_worker_url.query
    or parsed_worker_url.fragment
):
    st.error("Use the exact HTTPS workers.dev address supplied by Cloudflare. Custom domains are disabled for this free deployment.")
    st.stop()

if len(bootstrap_token) < 32:
    st.error("The Cloudflare bootstrap token is missing or too short. Configure the 32-character minimum server-side secret.")
    st.stop()


def _provision_company_credentials():
    """Provision/rotate a short-lived-use Hub credential for this verified company."""
    response = requests.post(
        f"{api_base_url}/api/v1/admin/tenants",
        headers={"Authorization": f"Bearer {bootstrap_token}"},
        json={"display_name": company_name, "external_company_id": company_id},
        timeout=20,
    )
    if not response.ok:
        raise RuntimeError("Cloudflare could not provision this company's integration.")
    payload = response.json()
    tenant_id = payload.get("tenant_id")
    hub_secret = payload.get("hub_ingestion_secret")
    if not isinstance(tenant_id, str) or not isinstance(hub_secret, str):
        raise RuntimeError("Cloudflare returned incomplete tenant credentials.")
    return {
        "tenant_id": tenant_id,
        "headers": {
            "Authorization": f"Bearer {hub_secret}",
            "X-Seepsight-Tenant": tenant_id,
        },
    }


st.markdown("#### Connect your Jira account")
st.write(
    "Generate a one-time pairing code for each Jira user you authorise. Generate and redeem codes one at a time; creating a new code invalidates the previous unused code. "
    "After the Worker URL is registered in Forge and the Jira connection screen is "
    "enabled, that user enters the code there. It expires after 10 minutes and can "
    "only be used once; only the redeeming Jira account is linked."
)

if st.button("Generate Jira pairing code", type="primary", use_container_width=True):
    st.session_state.pop("jira_pairing_code_result", None)
    try:
        credentials = _provision_company_credentials()
        response = requests.post(
            f"{api_base_url}/api/v1/hub/pairing-codes",
            headers=credentials["headers"],
            timeout=20,
        )
        if response.ok:
            payload = response.json()
            code = payload.get("pairing_code")
            expires_at = payload.get("expires_at")
            if isinstance(code, str) and len(code) >= 24 and isinstance(expires_at, str):
                st.session_state["jira_pairing_code_result"] = {
                    "code": code,
                    "expires_at": expires_at,
                }
            else:
                st.error("Cloudflare returned an incomplete pairing response.")
        else:
            st.error("A Jira pairing code could not be generated. Please retry.")
    except requests.RequestException:
        st.error("The Cloudflare service could not be reached. Please try again.")
    except RuntimeError as exc:
        st.error(str(exc))

pairing_result = st.session_state.get("jira_pairing_code_result")
if isinstance(pairing_result, dict):
    st.success(f"Pairing code generated for {company_name}.")
    st.code(pairing_result.get("code", ""), language=None)
    st.caption(f"Expires at: {pairing_result.get('expires_at')} (UTC)")
    st.warning("Treat this code like a password. Enter it only in your trusted Seepsight Jira app.")
    if st.button("Hide pairing code", key="hide_jira_pairing_code"):
        st.session_state.pop("jira_pairing_code_result", None)
        st.rerun()

st.divider()
st.markdown("#### Jira connection status")
st.write("Check how many Jira accounts are paired and when the latest findings snapshot was synced.")
if st.button("Refresh Jira connection status", use_container_width=True):
    try:
        credentials = _provision_company_credentials()
        response = requests.get(
            f"{api_base_url}/api/v1/hub/status",
            headers=credentials["headers"],
            timeout=20,
        )
        if response.ok:
            result = response.json()
            st.metric("Paired Jira accounts", int(result.get("linked_jira_accounts", 0)))
            if result.get("latest_analysis_id"):
                st.caption(
                    f"Latest sync: {result.get('latest_analysis_id')} · "
                    f"{result.get('finding_count', 0)} findings · "
                    f"{result.get('latest_sync_at', 'time unavailable')} UTC"
                )
            else:
                st.caption("No Seepsight findings have been synced to Jira yet.")
        else:
            st.error("The Jira connection status could not be retrieved.")
    except requests.RequestException:
        st.error("The Cloudflare service could not be reached. Please try again.")
    except RuntimeError as exc:
        st.error(str(exc))

st.divider()
st.markdown("#### Revoke Jira access")
st.write(
    "If your company needs to remove every linked Jira account, you can revoke all "
    "connections here. Each authorised user will need a new one-time pairing code."
)
if st.button("Review revoke-all action", use_container_width=True):
    st.session_state["confirm_revoke_all_jira"] = True

if st.session_state.get("confirm_revoke_all_jira"):
    st.warning("This will immediately revoke every Jira account currently linked to this company.")
    if st.button("Cancel revocation", key="cancel_revoke_all_jira"):
        st.session_state.pop("confirm_revoke_all_jira", None)
        st.rerun()

    if st.button("Confirm: revoke all Jira accounts", type="primary", use_container_width=True):
        try:
            credentials = _provision_company_credentials()
            response = requests.post(
                f"{api_base_url}/api/v1/hub/revoke-all",
                headers=credentials["headers"],
                timeout=20,
            )
            if response.ok:
                result = response.json()
                st.success(f"Revoked {result.get('revoked_count', 0)} Jira account connection(s).")
                st.session_state.pop("confirm_revoke_all_jira", None)
            else:
                st.error("Jira account access could not be revoked. Please retry.")
        except requests.RequestException:
            st.error("The Cloudflare service could not be reached. Please try again.")
        except RuntimeError as exc:
            st.error(str(exc))

st.divider()
st.markdown("#### Send latest completed findings to Jira")
st.write(
    "This publishes the latest saved analysis findings only. It does not send raw "
    "purchase orders, invoices, receipts, or complete source datasets."
)


def _json_value(value):
    if value is None:
        return None
    if isinstance(value, (pd.Timestamp, datetime, date)):
        return value.isoformat()
    if isinstance(value, (list, tuple, set)):
        return [_json_value(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items()}
    if hasattr(value, "item"):
        try:
            return _json_value(value.item())
        except (ValueError, TypeError):
            pass
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(value, (str, int, float, bool)):
        return value
    return str(value)



def _safe_analysis_tables(pack):
    """Serialize bounded analysis tables for the Cloudflare findings snapshot."""
    table_limits = {
        "evidence": 250,
        "exposure": 150,
        "monthly": 120,
        "supplier_month": 200,
        "commodity_month": 200,
        "risk": 200,
        "explanations": 100,
        "scorecard": 100,
    }
    tables = {name: [] for name in table_limits}
    byte_budget = 150_000
    used_bytes = 2

    for name, row_limit in table_limits.items():
        frame = pack.get(name)
        if not isinstance(frame, pd.DataFrame) or frame.empty:
            continue

        for record in frame.head(row_limit).to_dict("records"):
            clean = {}
            for key, value in record.items():
                safe_value = _json_value(value)
                if isinstance(safe_value, str):
                    safe_value = safe_value[:500]
                elif isinstance(safe_value, list):
                    safe_value = [
                        item[:120] if isinstance(item, str) else item
                        for item in safe_value[:20]
                    ]
                clean[str(key)[:80]] = safe_value

            encoded_size = len(json.dumps(clean, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) + 1
            if used_bytes + encoded_size > byte_budget:
                return tables
            tables[name].append(clean)
            used_bytes += encoded_size

    return tables


if st.button("Sync latest findings", use_container_width=True):
    try:
        pack = workspace.restore_latest(company_id)
        if not isinstance(pack, dict) or not pack.get("analysis_id"):
            st.warning("There is no saved completed analysis to sync yet. Run and save an analysis first.")
        else:
            findings = pack.get("findings")
            if not isinstance(findings, pd.DataFrame):
                st.error("The saved analysis has no readable findings table.")
            else:
                allowed = {
                    "finding_id", "finding_type", "entity", "severity",
                    "affected_orders", "leakage", "orders_held", "first_seen",
                    "last_seen", "po_id", "po_ids", "supplier_count", "supplier_names",
                    "evidence",
                }
                rows = []
                for record in findings.to_dict("records"):
                    clean = {key: _json_value(value) for key, value in record.items() if key in allowed}
                    for key, value in list(clean.items()):
                        if isinstance(value, str):
                            clean[key] = value[:900 if key == "evidence" else 180]
                        elif isinstance(value, list):
                            limit = 20 if key in {"po_ids"} else 10
                            clean[key] = [
                                str(item)[:120] if item is not None else None
                                for item in value[:limit]
                            ]
                    clean["currency"] = str(pack.get("cur") or "NGN")[:8]
                    if "po_ids" not in clean and clean.get("po_id"):
                        clean["po_ids"] = [str(clean.pop("po_id"))[:120]]
                    rows.append(clean)
                payload = {
                    "analysis_id": str(pack["analysis_id"]),
                    "results_status": "complete",
                    "findings": rows,
                    "analysis_context": {
                        "company_name": str(pack.get("name") or company_name)[:120],
                        "currency": str(pack.get("cur") or "NGN")[:8],
                        "kind": str(pack.get("kind") or "company")[:32],
                        "dataset_group_id": str(pack.get("dataset_group_id") or "")[:160] or None,
                    },
                    "analysis_tables": _safe_analysis_tables(pack),
                }
                credentials = _provision_company_credentials()
                response = requests.post(
                    f"{api_base_url}/api/v1/hub/findings",
                    headers=credentials["headers"],
                    json=payload,
                    timeout=30,
                )
                if response.ok:
                    result = response.json()
                    st.success(f"Synced {result.get('finding_count', 0)} findings from analysis {result.get('analysis_id')}.")
                else:
                    st.error("The findings sync was rejected. No Jira data was changed.")
    except requests.RequestException:
        st.error("The Cloudflare findings service could not be reached.")
    except RuntimeError as exc:
        st.error(str(exc))
    except Exception:
        st.error("The latest company analysis could not be prepared for secure sync.")

st.caption(
    "The existing Hub continues to use its current Firebase sign-in and company workspace. "
    "The Jira/Rovo API, findings snapshot and task store are hosted separately on Cloudflare. "
    "Google Cloud Run, Google Workload Identity Federation and new Firestore dependencies "
    "are not used by this integration."
)
