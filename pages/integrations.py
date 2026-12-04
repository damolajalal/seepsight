from seepsight import jira_integration, ui


ui.page_header(
    "Integrations",
    "Connect your company's procurement intelligence to Jira and Rovo.",
)

jira_integration.render()
