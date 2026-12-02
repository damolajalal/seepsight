"""Company integrations for connecting Seepsight to Jira through Cloudflare Free."""

from datetime import date, datetime

import pandas as pd
import requests
import streamlit as st

from seepsight import company_store, ui, workspace

ui.page_header(
    "Integrations",
    "Connect your company's Seepsight findings to Jira using the no-Google-Cloud Cloudflare backend.",
)

account = st.session_state.get("seepsight_auth", {})
account = account if isinstance(account, dict) else {}
uid = account.get("uid")
role = str(account.get("role") or "").strip().lower()
company_name = str(account.get("company_name") or "your company")
company_id = str(account.get("company_id") or "")
is_admin = role in {"owner", "admin"}

st.markdown("### Jira")
st.write(
    "Link this company's Seepsight workspace to Jira. The connection sends "
    "only completed, allowlisted findings to the separate Cloudflare D1 store."
)
st.caption("Company workspace")
st.write(company_name)

if not is_admin or not isinstance(uid, str) or not uid:
    st.info("Only a verified company owner or administrator can connect Jira.")
    st.stop()

# Resolve membership from the server-side company records. Do not trust a
# company ID or role supplied by a browser control.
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
encryption_key = str(cloudflare.get("encryption_key", "") or "").strip()

if not api_base_url or not bootstrap_token or not encryption_key:
    st.warning(
        "Cloudflare deployment settings are not configured yet. This page will "
        "be ready after the Worker is deployed and its server-side secrets are added."
    )
    st.code(
        '[cloudflare]\n'
        'base_url = "https://YOUR-WORKER.YOUR-SUBDOMAIN.workers.dev"\n'
        'bootstrap_token = "SET-IN-STREAMLIT-SECRETS"\n'
        'encryption_key = "FERNET-KEY-GENERATED-DURING-DEPLOYMENT"'
    )
    st.stop()

if not api_base_url.startswith("https://"):
    st.error("The Cloudflare Worker address must use HTTPS.")
    st.stop()

try:
    saved_credentials = company_store.get_cloudflare_jira_credentials(uid)
except Exception:
    st.error("The company's saved Jira integration credentials could not be loaded.")
    st.stop()

if not saved_credentials:
    st.markdown("#### Set up this company's secure connection")
    st.write(
        "Create a separate Cloudflare tenant for this company. The Hub credential "
        "will be encrypted before it is saved to the company's private integration record."
    )
    if st.button("Set up company Jira connection", type="primary", use_container_width=True):
        try:
            response = requests.post(
                f"{api_base_url}/api/v1/admin/tenants",
                headers={"Authorization": f"Bearer {bootstrap_token}"},
                json={"display_name": company_name, "external_company_id": company_id},
                timeout=20,
            )
            if not response.ok:
                st.error("Cloudflare could not provision this company workspace. Check deployment settings and try again.")
            else:
                payload = response.json()
                tenant_id = payload.get("tenant_id")
                hub_secret = payload.get("hub_ingestion_secret")
                if not isinstance(tenant_id, str) or not isinstance(hub_secret, str):
                    st.error("Cloudflare returned an incomplete provisioning response.")
                else:
                    company_store.save_cloudflare_jira_credentials(uid, tenant_id, hub_secret)
                    st.success("This company's Cloudflare workspace is ready.")
                    st.rerun()
        except requests.RequestException:
            st.error("The Cloudflare service could not be reached. Please try again.")
    st.stop()

tenant_id = saved_credentials["tenant_id"]
hub_secret = saved_credentials["hub_secret"]
headers = {
    "Authorization": f"Bearer {hub_secret}",
    "X-Seepsight-Tenant": tenant_id,
}

st.markdown("#### Connect your Jira account")
st.write(
    "Generate a one-time pairing code. After the Worker URL is registered in Forge and the Jira connection screen is enabled, enter the code there. "
    "It expires after 10 minutes and can only be used once."
)

if st.button("Generate Jira pairing code", type="primary", use_container_width=True):
    st.session_state.pop("jira_pairing_code_result", None)
    try:
        response = requests.post(
            f"{api_base_url}/api/v1/hub/pairing-codes",
            headers=headers,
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
                    "last_seen", "po_ids", "supplier_count", "supplier_names",
                    "evidence",
                }
                rows = []
                for record in findings.to_dict("records"):
                    clean = {key: _json_value(value) for key, value in record.items() if key in allowed}
                    clean["currency"] = str(pack.get("cur") or "NGN")
                    if "po_ids" not in clean and clean.get("po_id"):
                        clean["po_ids"] = [clean.pop("po_id")]
                    rows.append(clean)
                payload = {
                    "analysis_id": str(pack["analysis_id"]),
                    "results_status": "complete",
                    "findings": rows,
                }
                response = requests.post(
                    f"{api_base_url}/api/v1/hub/findings",
                    headers=headers,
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
    except Exception:
        st.error("The latest company analysis could not be prepared for secure sync.")

st.caption(
    "The Seepsight Hub still uses its existing Firebase authentication and company records. "
    "The Jira/Rovo API, findings snapshot and task store are hosted separately on Cloudflare; "
    "Google Cloud Run and Google Workload Identity Federation are not used."
)
