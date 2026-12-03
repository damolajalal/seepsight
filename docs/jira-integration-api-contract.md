# Seepsight Hub–Jira integration API contract

Status: implementation contract draft; not deployed.

## Current Hub client contract

The existing `pages/integrations.py` calls a Cloudflare Worker base URL from server-side Streamlit secrets. The Worker must implement these routes:

| Method | Path | Purpose | Hub request/response |
|---|---|---|---|
| POST | `/api/v1/admin/tenants` | Provision or retrieve the verified company's integration tenant | Bootstrap bearer token; JSON `display_name`, `external_company_id`; returns `tenant_id`, `hub_ingestion_secret` |
| POST | `/api/v1/hub/pairing-codes` | Issue a one-time Jira user pairing code | Tenant bearer credential and `X-Seepsight-Tenant`; returns `pairing_code`, `expires_at` |
| GET | `/api/v1/hub/status` | Read integration status | Returns `linked_jira_accounts`, and optionally `latest_analysis_id`, `finding_count`, `latest_sync_at` |
| POST | `/api/v1/hub/revoke-all` | Revoke all Jira user links for this company | Tenant bearer credential; returns `revoked_count` |
| POST | `/api/v1/hub/findings` | Publish the latest completed, allowlisted findings snapshot | JSON `analysis_id`, `results_status: complete`, `findings[]`; returns `analysis_id`, `finding_count` |

The Hub validates that the signed-in user is a verified company owner or administrator before making these calls. It sends only allowlisted finding fields, not raw purchase orders, invoices, receipts, or source datasets.

## Required security behaviour

1. Derive the company identity on the Hub server from its verified Firebase/Firestore membership. Never accept a browser-supplied company ID or role as authority.
2. Keep the bootstrap token and per-tenant ingestion secret server-side. Never return either secret to the browser or log them.
3. Store only a hash of each high-entropy, one-time pairing code. Expire codes after 10 minutes, consume atomically once, and invalidate the previous unused code when a new one is issued.
4. Bind a redeemed code to exactly one Atlassian site and account. Re-check the Seepsight user's active company membership when redeeming and on every protected read.
5. Scope every status, revoke, and findings operation to the authenticated tenant. Reject cross-tenant identifiers and oversized payloads.
6. Revoke-all must invalidate every active Jira account link for that tenant and write an audit event.
7. Record audit events for pairing, revocation, findings publication, and Jira reads. Do not include raw source documents or credentials in audit metadata.
8. The Forge side must authenticate requests using the installed app's verified Atlassian identity (FIT/JWT validation); CORS alone is not authentication.

## Architecture decision required before implementation

There are currently two incompatible implementations in the repositories:

- The Hub client expects a Cloudflare Worker API and tenant-scoped bearer credentials.
- The Jira repository contains a FastAPI service intended for Google Cloud Run, with Forge FIT validation and Firebase/Firestore-backed account linking. Its current routes are `/api/v1/jira/link`, `/context`, `/overview`, and `/analyses`; it does not implement the Hub routes above.

Do not deploy either service or add a second source of truth until the integration owner explicitly selects the runtime and data ownership model. The agreed product requirement is that Seepsight's company data remains authoritative in its existing company workspace; Jira receives only the approved findings snapshot and must not become a parallel source of truth.

## Acceptance tests

- A non-admin company member cannot provision, issue pairing codes, sync findings, or revoke access.
- Tenant A cannot read, sync, or revoke Tenant B's data, even if it supplies Tenant B's identifiers.
- A pairing code expires after 10 minutes, can be redeemed once only, and links only the redeeming Jira account.
- Generating a new code invalidates the previous unused code.
- Revocation takes effect on the next protected Jira request.
- Findings sync accepts only a completed analysis and the Hub allowlist; repeated sync of the same analysis is idempotent.
- Jira can retrieve only the linked company's approved findings; unlinked or revoked accounts receive no data.
- No secrets or raw procurement source documents appear in logs, responses, or audit metadata.
- Health checks expose liveness only and do not reveal dependency credentials or tenant data.

## Deployment status

No Cloudflare Worker deployment or Cloud Run deployment is confirmed by this contract. Deployment configuration and secrets must be supplied only after implementation tests pass and the cost implications are reviewed.