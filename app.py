import streamlit as st

st.set_page_config(
    page_title="Seepsight",
    page_icon="📦",
    layout="wide",
)

from seepsight import auth, ui, workspace  # noqa: E402


# Apply the application-wide design system.
ui.inject_css()


# ---------------------------------------------------------
# PUBLIC WEBSITE
# ---------------------------------------------------------

def public_welcome():
    """Display the public landing page to logged-out visitors."""
    auth.require_auth()


# ---------------------------------------------------------
# AUTHENTICATED WORKSPACE
# ---------------------------------------------------------

def authenticated_pages():
    """Define navigation available to authenticated company users."""

    return {
        "": [
            st.Page(
                "pages/demo.py",
                title="Judge demo",
                icon=":material/science:",
            ),
            st.Page(
                "pages/ask_hybrid.py",
                title="Ask Gemini",
                icon=":material/auto_awesome:",
            ),
            st.Page(
                "pages/overview.py",
                title="Overview",
                icon=":material/dashboard:",
                default=True,
            ),
            st.Page(
                "pages/connect.py",
                title="Connect your data",
                icon=":material/database:",
            ),
            st.Page(
                "pages/findings.py",
                title="Findings",
                icon=":material/troubleshoot:",
            ),
            st.Page(
                "pages/suppliers.py",
                title="Suppliers",
                icon=":material/local_shipping:",
            ),
            st.Page(
                "pages/cases.py",
                title="Cases and actions",
                icon=":material/task_alt:",
            ),
            st.Page(
                "pages/ask.py",
                title="Ask Seepsight",
                icon=":material/chat:",
            ),
            st.Page(
                "pages/reports.py",
                title="Reports",
                icon=":material/analytics:",
            ),
            st.Page(
                "pages/integrations.py",
                title="Integrations",
                icon=":material/extension:",
            ),
        ],
        "Account": [
            st.Page(
                "pages/profile.py",
                title="Company profile",
                icon=":material/business:",
            ),
            st.Page(
                "pages/settings.py",
                title="Settings",
                icon=":material/settings:",
            ),
        ],
    }


# ---------------------------------------------------------
# DYNAMIC NAVIGATION AND ACCESS CONTROL
# ---------------------------------------------------------

account = st.session_state.get("seepsight_auth")

if not account:
    # Logged-out visitors can access only the public welcome page.
    page = st.navigation(
        [
            st.Page(
                public_welcome,
                title="Welcome",
                icon=":material/home:",
                default=True,
            ),
            st.Page(
                "pages/demo.py",
                title="Judge demo",
                icon=":material/science:",
            )
        ]
    )

    page.run()

else:
    # Authenticated users receive the complete company workspace.
    page = st.navigation(authenticated_pages())

    # Display authenticated account information and branding.
    auth.require_auth()

    # Demo workspaces are not part of the authenticated product. Clear any
    # stale demo/session-only workspace left in a browser session by an older release.
    st.session_state.pop("seepsight_demo_mode", None)
    previous_workspace = st.session_state.get("mine")
    if isinstance(previous_workspace, dict) and (
        previous_workspace.get("session_only")
        or str(previous_workspace.get("kind", "company")).strip().lower() == "demo"
    ):
        for key in ("mine", "seepsight_demo_workspace", "cases"):
            st.session_state.pop(key, None)

    ui.sidebar_header()
    st.sidebar.caption("PRIVATE COMPANY WORKSPACE")
    st.sidebar.caption("Procurement data is stored under your authenticated company account.")

    # Render the selected workspace page.
    page.run()
