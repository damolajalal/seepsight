"""Company integrations for connecting Seepsight to Jira."""

from urllib.parse import urlparse

import requests
import streamlit as st

from seepsight import ui

ui.page_header(
    "Integrations",
    "Connect Seepsight with the tools your team uses to investigate and resolve procurement findings.",
)

account = st.session_state.get("seepsight_auth", {})
account = account if isinstance(account, dict) else {}
role = str(account.get("role") or "").strip().lower()
company_name = str(account.get("company_name") or "your company")
is_admin = role in {"owner", "admin"}

st.markdown("### Jira")
st.write(
    "Link your company's Seepsight workspace to Jira. Once connected, "
    "authorised Jira users can use Seepsight Procurement Intelligence to "
    "review company findings within their investigation workflow."
)
st.caption("Company workspace")
st.write(company_name)

if not is_admin:
    st.info("Only a company owner or administrator can connect Jira.")
    st.stop()

jira_config = st.secrets.get("jira_api", {})
api_base_url = str(jira_config.get("base_url", "") or "").strip().rstrip("/")
parsed = urlparse(api_base_url) if api_base_url else None

if not api_base_url:
    st.warning(
        "Jira connection is being prepared. The secure Seepsight API must be "
        "deployed and its HTTPS address added to Streamlit secrets before a "
        "pairing code can be generated."
    )
    st.code('[jira_api]\nbase_url = "https://YOUR-DEPLOYED-API-HOST"')
    st.stop()

if parsed.scheme != "https" or not parsed.netloc:
    st.error("The Jira API address must be a valid HTTPS URL.")
    st.stop()

token = account.get("id_token")
if not isinstance(token, str) or not token.strip():
    st.error("Your sign-in session is incomplete. Please sign out and sign in again.")
    st.stop()

st.markdown("#### Connect your company workspace")
st.write(
    "Generate a one-time pairing code, then enter it in the Seepsight app "
    "inside your Jira site. The code expires after 10 minutes and can only be used once."
)

if st.button("Generate Jira pairing code", type="primary", use_container_width=True):
    st.session_state.pop("jira_pairing_code_result", None)
    try:
        response = requests.post(
            f"{api_base_url}/api/v1/jira/pairing-code",
            headers={"Authorization": f"Bearer {token}"},
            timeout=20,
        )
        if response.ok:
            payload = response.json()
            code = payload.get("code")
            expires_at = payload.get("expires_at")
            if isinstance(code, str) and len(code) >= 24 and isinstance(expires_at, str):
                st.session_state["jira_pairing_code_result"] = {
                    "code": code,
                    "expires_at": expires_at,
                    "company_name": payload.get("company_name") or company_name,
                }
            else:
                st.error("The API returned an incomplete pairing response. Please retry.")
        elif response.status_code == 401:
            st.error("Your sign-in has expired. Sign out and sign in again, then retry.")
        elif response.status_code == 403:
            try:
                message = response.json().get("detail", "Your account is not authorised to connect Jira.")
            except ValueError:
                message = "Your account is not authorised to connect Jira."
            st.error(message)
        else:
            st.error("A pairing code could not be generated. Please try again later.")
    except requests.RequestException:
        st.error("The Jira connection service could not be reached. Please try again later.")

result = st.session_state.get("jira_pairing_code_result")
if isinstance(result, dict):
    st.success(f"Pairing code generated for {result.get('company_name') or company_name}.")
    st.code(result.get("code", ""), language=None)
    st.caption(f"Expires at: {result.get('expires_at')} (UTC)")
    st.warning(
        "Treat this code like a password. Enter it only in your trusted Seepsight "
        "Jira app. Do not share it in chat, email or screenshots."
    )
    if st.button("Hide pairing code", key="hide_jira_pairing_code"):
        st.session_state.pop("jira_pairing_code_result", None)
        st.rerun()

st.divider()
st.markdown("#### Connection status")
st.info(
    "The pairing workflow is not yet live until the Seepsight Jira API is deployed "
    "and the Jira app is configured with that service. Generating a code alone "
    "does not mean Jira is connected."
)
