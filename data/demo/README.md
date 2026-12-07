# Seepsight Demo Workspace dataset

This folder contains the bundled synthetic procurement analysis used by the authenticated **Seepsight Demo Workspace**.

## Core analysis

- 2,400 simulated purchase-order records were analysed.
- 467 supporting evidence rows are linked to four seeded core review scenarios.
- Reporting currency: NGN.
- The core analysis pack includes findings, evidence, supplier exposure, monthly trends, supplier-month trends, risk-order examples, and a scorecard.
- Four core detector pipelines are marked ready in the source analysis: short delivery, invoice price above PO price, slow approvals, and supplier performance decline.

## Supplemental procurement source tables

The `supplemental_tables` directory includes all 16 registered procurement dataset categories:

1. Purchase orders
2. Goods receipts / deliveries
3. Supplier invoices
4. Approvals
5. Supplier master
6. Products / items
7. Inventory / stock
8. Payments
9. Purchase requisitions
10. Contracts
11. Quotations / bids
12. Returns / disputes
13. Branches / locations
14. Purchase-order price amendments
15. Approved budgets
16. Commodity market reference examples

The market-price rows are explicitly synthetic demonstration references, not live market quotations or verified external benchmark data.

## Additional demo control checks

Fourteen additional control detector functions are executed against the supplemental demo tables and shown on the Findings page. They cover duplicate invoices, duplicate purchase orders, contract price differences, unapproved suppliers, inventory reorder levels, duplicate payment references, payment/invoice reconciliation, expired contracts, repeated returns, rejected receipts, rejected requisitions, invoice quantity versus accepted receipts, and purchase commitments versus approved budgets.

These are supplemental demo checks using the included sample tables. They are not represented as general availability for every customer upload. Missing or incomplete customer fields must remain not ready, not clean.

## Important limitations

- All companies, suppliers, orders, dates, values, and scenarios are synthetic and illustrative.
- The scorecard describes planted examples in this synthetic dataset; it is not evidence of real-world model performance.
- Identified exposure is an amount for investigation, not a confirmed loss, recovered amount, or proof of misconduct.
- Supplemental detector results are review candidates. Confirm source documents, approvals, contract scope, status chronology, currency, unit of measure, and receipt coverage before acting.
- There are no live commodity-market quotations in this pack.

## Runtime behaviour

The app loads this pack into the authenticated user's Streamlit session only when that account has no saved company analysis. It is not written to Firestore as customer data. Demo case edits are session-local. A Streamlit restart reloads the bundled files from the repository; it does not delete them.

Gemini is invoked only after the user submits a question or requests an explanation. Demo Gemini questions use the bundled synthetic records and control results, and do not retrieve company-specific saved datasets.
