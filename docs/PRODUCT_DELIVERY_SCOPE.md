# Seepsight product delivery scope

This document is the working acceptance scope for Seepsight. It is not a claim that every capability below is already implemented.

## Product outcome

Seepsight must help an organisation understand what happened in procurement, why it happened, what decision is justified by the evidence, and how to execute and measure that decision.

## Four connected product pillars

1. **Procurement intelligence — what happened?** Spend, commodity prices, seasonal movements, supplier performance, purchasing trends, budgets, inventory, delivery performance and approval delays.
2. **Risk and root-cause intelligence — why did it happen?** Procurement irregularities, price variation, seasonal exposure, supplier failures, approval delays, compliance gaps and financial discrepancies.
3. **Decision intelligence — what should happen next?** Evidence-supported options such as investigate, negotiate, correct, adjust timing, diversify suppliers, change budgets or inventory, and escalate.
4. **Action and execution intelligence — how will it happen?** Assign owners, target dates, approvals, actions, progress, resolution outcomes and measured results.

## Detector expansion: target of approximately 20

The current engine's `DETECTORS` readiness contract lists **14 detector/readiness entries** (the six core transaction detectors plus data-quality/statistical readiness entries), not twenty: short delivery, invoice price above PO price, slow approvals, late delivery, overdue order awaiting receipt confirmation, supplier performance decline, defective goods, procurement compliance exception, missing delivery date, missing defect information, invalid delivery date sequence, delivery status inconsistency, statistical unit-price outlier, and unusual order quantity.

The 14-entry readiness registry is separate from multi-table controls implemented in `seepsight/control_detectors.py` and invoked by the engine when source tables are supplied. The table below distinguishes implemented controls from partial or unverified coverage. Runtime availability always depends on mapped fields and source evidence. A function's presence alone is not proof that it runs for every upload or that its business rule is fully accepted.

| # | Detector | Minimum evidence / source | Code status on this branch |
|---|---|---|---|
| 1 | Short delivery | PO ordered quantity and confirmed receipt quantity | Core detector; dataset readiness gated |
| 2 | Invoice price above PO price | PO unit price, invoice unit price and invoice quantity | Core detector; dataset readiness gated |
| 3 | Slow approvals | Approval requested and completed timestamps; company SLA | Core detector; dataset readiness gated |
| 4 | Late delivery | Promised and actual receipt dates | Core detector; dataset readiness gated |
| 5 | Overdue order awaiting receipt confirmation | Promised date and explicit absence of receipt confirmation | Core detector; dataset readiness gated |
| 6 | Supplier performance deterioration | Sufficient dated supplier delivery / fill-rate history | Core detector; dataset readiness gated |
| 7 | Duplicate supplier invoices | Invoice number or stable invoice ID, supplier and amount | Implemented multi-table control |
| 8 | Duplicate purchase orders | Stable PO ID and duplicate-aware source records | Implemented multi-table control |
| 9 | Split purchase orders around approval limits | Related POs, supplier IDs, dates, product/category, department, approval stage and explicit authority limits | Partial: evidence-gated review is integrated using a company-supplied authority matrix; it groups same-supplier, same-currency, same-threshold, same-product/category and same-department POs within a configurable window (7 days by default), where each PO is at least 80% of but below its limit and the cluster crosses that limit. It is a review candidate, not proof of deliberate splitting; requester/requisition-level corroboration remains a follow-up |
| 10 | Unapproved or inactive supplier used | Supplier master status and PO supplier identity | Implemented multi-table control (explicit supplier status) |
| 11 | Purchase outside contract validity | PO date and contract start/end dates | Implemented multi-table control |
| 12 | Contract price violation | Contract unit price, PO/invoice price, comparable unit and currency | Implemented multi-table control |
| 13 | Invoice quantity overbilling | Invoice quantity and accepted/received quantity; distinct from simple late receipt | Implemented multi-table control |
| 14 | Payment-to-invoice discrepancy | Payment transactions, invoice amount, currency and references | Implemented reconciliation controls: duplicate payment, overage and unmatched invoice; not one generic discrepancy rule |
| 15 | Payment without a matched PO/invoice | Payment, invoice and PO identifiers with reconciliation status | Implemented for unmatched invoice and unmatched PO review; requires a supplied PO register and comparable supplier/currency context where provided |
| 16 | Budget overrun | Approved budget by period/category/cost centre and actual commitments/spend | Implemented commitment-over-budget control |
| 17 | Purchase without required approval | Requisition/PO approval history and applicable policy | Partial: explicit approval-limit comparison is integrated when PO totals/currency, mapped approval stage and a company-supplied authority matrix are present; over-limit results are review candidates, not proof of unauthorised purchasing. Generic approval-policy enforcement remains unestablished |
| 18 | Poor-quality or rejected goods | Inspection/quality status, accepted/rejected quantities and reason | Implemented multi-table control |
| 19 | Supplier concentration exposure | Supplier-level spend and total comparable spend over a defined period | Implemented as a separate currency-isolated supplier-dependency analysis (spend share, top-three share, HHI and effective supplier count); not emitted as a standalone risk finding/detector |
| 20 | Inventory below reorder / stockout risk | Dated stock-on-hand, reorder point, receipts/issues and lead time | Implemented reorder-risk control |

Additional useful signals (including unusual purchasing/payment patterns, repeated returns/disputes and amendment-control breaches) should be added where they can be tested as distinct controls. They must not be silently counted as implemented detectors.

### Detector acceptance rules

- A detector is active only when its rule, evidence output, missing-data behaviour and regression tests exist.
- Show readiness as **Ready**, **Not applicable**, or **Skipped — missing evidence**. Missing fields must never be treated as zero risk.
- Keep detector findings separate where their control purpose differs; prevent duplicate financial exposure from being summed twice.
- Thresholds such as approval limits and budget limits must be configurable to company policy.
- Do not infer fraud or intent from an anomaly. Use review language and show the supporting records.
- Do not claim all twenty can run on every upload. Explain required tables and fields.

## Agricultural and commodity market intelligence

This is a distinct module, not a reason to force market datasets through procurement leak detectors.

- Analyse historical purchase prices, quantities, spend, commodity/product, month/season, supplier and location where available.
- Compare prices only when commodity, grade/quality, unit, currency, location, date and delivery terms are comparable.
- Keep internal historical purchase prices separate from external market benchmarks.
- External benchmarks require sourced, dated regional market data; do not fabricate benchmarks.
- Do not infer harvest/off-season, scarcity, or causation from calendar timing alone.
- Consider quality, transport/delivery terms, storage and financing costs before recommending purchase timing.
- Report data coverage and uncertainty; distinguish an observed pattern from a causal explanation.

## Company security, data and integrations

- Preserve company/workspace isolation across uploaded data, analysis, AI context, findings, cases, reports and connectors.
- Keep credentials server-side; never expose secrets in logs, prompts, browser code or reports.
- Support CSV/Excel and database connectors where configured, with read-only access by default where feasible.
- Auto-map varied column names and formats; ask for confirmation where confidence is low or required fields are absent.
- Keep optional AI explanations grounded in deterministic calculations and the active company's evidence.
- Do not make paid billing, upgrades or paid service activation part of delivery without explicit approval.

## Decision, action and outcome measurement

- Recommendations must cite the evidence and distinguish observed facts, hypotheses and suggested actions.
- Track owner, target date, status, activity history, resolution outcome and supporting evidence.
- Distinguish potential exposure from confirmed loss, recovery or realised savings.
- Measure implemented actions, confirmed recoveries, risks resolved, supplier performance changes and process/cycle-time improvements.

## Release and verification rules

- `feature/company-auth` remains the development/testing branch.
- `main` remains the public/judges branch; promote only reviewed, tested changes selectively.
- Preserve existing pages, authentication, integrations, company isolation, data handling and deployment configuration.
- Do not merge untested work or claim production deployment based only on a green pull-request check.
- Keep the separate Seepsight Intelligence for Jira project and its credentials/configuration untouched.
- Verify GitHub checks, live deployment, sign-in, tenant isolation, data upload/analysis, AI grounding, cases/actions and report generation independently.

## Delivery status at this revision

- Implemented in the development/release work: unit-aware historical commodity purchase-price analysis; conservative seasonal pattern handling; evidence-grounded severity-first action plans; case target dates and resolution outcomes.
- Current engine readiness contract: **14 entries**. This is not a claim that all 14 are active for every dataset or that all twenty expansion targets are complete.
- Not yet established as complete: full twenty-detector implementation; external regional market benchmark feeds; complete end-to-end production verification of all integrations and tenant workflows.
- The release PR must remain separate from development work until its review/merge is explicitly authorised.
