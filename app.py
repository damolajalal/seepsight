import streamlit as st

st.set_page_config(
    page_title="Seepsight",
    page_icon="📦",
    layout="wide",
)

from seepsight import auth, global_agent, ui, workspace  # noqa: E402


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
        "Procurement": [
            st.Page(
                "pages/overview.py",
                title="Overview",
                icon=":material/dashboard:",
                default=True,
            ),
            st.Page(
                "pages/analysis.py",
                title="Analysis",
                icon=":material/monitoring:",
            ),
            st.Page(
                "pages/check_before_pay.py",
                title="Check Before You Pay",
                icon=":material/receipt_long:",
            ),
            st.Page(
                "pages/reorder_planner.py",
                title="Reorder Planner",
                icon=":material/inventory_2:",
            ),
        ],
        "Suppliers & market": [
            st.Page(
                "pages/suppliers.py",
                title="Suppliers",
                icon=":material/local_shipping:",
            ),
            st.Page(
                "pages/supplier_scorecard.py",
                title="Supplier Scorecard",
                icon=":material/assessment:",
            ),
            st.Page(
                "pages/price_check.py",
                title="Best Price Check",
                icon=":material/price_check:",
            ),
            st.Page(
                "pages/price_trends.py",
                title="Price Trends",
                icon=":material/show_chart:",
            ),
        ],
        "Findings & performance": [
            st.Page(
                "pages/findings.py",
                title="Findings",
                icon=":material/troubleshoot:",
            ),
            st.Page(
                "pages/cases.py",
                title="Cases and actions",
                icon=":material/task_alt:",
            ),
            st.Page(
                "pages/goals.py",
                title="Goals & Performance",
                icon=":material/flag:",
            ),
            st.Page(
                "pages/reports.py",
                title="Reports",
                icon=":material/analytics:",
            ),
        ],
        "Data & intelligence": [
            st.Page(
                "pages/connect.py",
                title="Connect your data",
                icon=":material/database:",
            ),
            st.Page(
                "pages/ask.py",
                title="Seepsight AI Agent",
                icon=":material/chat:",
            ),
            st.Page(
                "pages/ask_hybrid.py",
                title="Ask Gemini Hybrid AI",
                icon=":material/auto_awesome:",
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
            )
        ]
    )

    page.run()

else:
    # Authenticated users receive the complete company workspace.
    page = st.navigation(authenticated_pages())

    # Display authenticated account information and branding.
    auth.require_auth()

    # Restore the authenticated company's own analysis, or attach the bundled
    # read-only demo workspace when the account has no procurement analysis.
    active_workspace = workspace.current(allow_empty=True)

    ui.sidebar_header()
    if isinstance(active_workspace, dict) and active_workspace.get("demo_mode"):
        st.sidebar.markdown("### Seepsight Demo Workspace")
        st.sidebar.caption("Illustrative procurement data · Ready to explore")
        profile = active_workspace.get("demo_profile") or {}
        st.sidebar.caption("2,400 analysed purchase orders · 467 linked evidence rows")
        st.sidebar.caption(
            f"{profile.get('supplemental_dataset_count', 0)} supplemental source tables · "
            "14 additional demo control checks"
        )
        st.sidebar.info(
            "Synthetic demonstration records only. Demo case changes remain local "
            "to this session and cannot overwrite company records."
        )
        st.sidebar.caption(
            "Four core detector pipelines are ready in the main analysis. The 14 "
            "additional checks are demo-only examples using supplemental sample tables; "
            "they are not claimed as enabled for every customer upload."
        )
        if active_workspace.get("demo_fallback_notice"):
            st.sidebar.warning(
                "Your saved workspace could not be checked just now. The demo is "
                "available while we retry; your company records have not been changed."
            )
        if st.session_state.get("seepsight_force_demo_workspace") == active_workspace.get("company_id"):
            if st.sidebar.button("Return to my company data", use_container_width=True):
                st.session_state.pop("seepsight_force_demo_workspace", None)
                st.session_state.pop("mine", None)
                st.session_state.pop("cases", None)
                st.rerun()
    else:
        st.sidebar.caption("PRIVATE COMPANY WORKSPACE")
        st.sidebar.caption("Procurement data is stored under your authenticated company account.")
        if st.sidebar.button("Explore Seepsight Demo Workspace", use_container_width=True):
            st.session_state["seepsight_force_demo_workspace"] = str(
                (st.session_state.get("seepsight_auth") or {}).get("company_id") or ""
            )
            st.session_state.pop("mine", None)
            st.session_state.pop("cases", None)
            st.rerun()

    # Keep the agent available even before the company has uploaded its first dataset.
    agent_workspace = active_workspace if isinstance(active_workspace, dict) else {
        "company_id": account.get("company_id"),
        "cur": account.get("currency", "NGN"),
        "demo_mode": False,
    }

    # Render the persistent page-aware agent before the selected page content.
    global_agent.render(
        agent_workspace,
        getattr(page, "title", "Current page"),
    )

    # Render the selected workspace page.
    page.run()
