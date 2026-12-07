# Seepsight Demo Workspace dataset

This folder contains a bundled, synthetic procurement analysis used by the authenticated **Seepsight Demo Workspace**.

## Dataset profile

- 2,400 simulated purchase-order records were analysed.
- 467 supporting evidence rows are linked to four seeded review scenarios.
- Reporting currency: NGN.
- The included analysis pack contains findings, evidence, supplier exposure, monthly trends, supplier-month trends, risk-order examples, and a scorecard.
- The source analysis reports 15 mapped procurement fields and four ready detector paths: short delivery, invoice price above PO price, slow approvals, and supplier performance decline.

## Important limitations

- All companies, suppliers, orders, dates, values, and scenarios are synthetic and illustrative.
- The scorecard describes planted examples in this synthetic dataset; it is not evidence of real-world model performance.
- Identified exposure is an amount for investigation, not a confirmed loss, recovered amount, or proof of misconduct.
- The demo does not claim coverage for every procurement control. Additional controls require their own source tables and fields. Missing fields must be shown as not ready, never as a clean result.
- There are no live commodity-market quotations in this pack.

## Runtime behaviour

The app loads this pack into the authenticated user's Streamlit session only when that account has no saved company analysis. It is not written to Firestore as customer data. Case edits are session-local. A restart reloads the bundled files from the repository; it does not delete them.

Gemini is invoked only after the user submits a question or requests a finding explanation. Demo questions use the bundled records and do not retrieve company-specific saved datasets.
