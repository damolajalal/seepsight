# Temporal procurement intelligence

This feature extends the existing Seepsight analysis pack without replacing the detection engine, company workspace, or AI providers.

## Metrics produced

The validated order ledger now produces:
- Monthly company and supplier summaries for spend, late-delivery rate, average days late, fill rate, short units, shortfall rate, invoice price discrepancies and exposure, and slow-approval counts/rates.
- Monthly commodity/product summaries from the full order ledger, not only the rows already flagged as findings.
- Quantity-weighted average agreed purchase price by commodity and month, plus price-observation counts and unit-of-measure context. Rows with mixed units are not blended into one unit price.
- A conservative per-order potential-exposure measure that uses the larger of the quantity-exposure and price-variance components to avoid adding overlapping amounts for the same order.

The new `commodity_month` table is saved with the existing data pack and persisted with the authenticated company workspace. Older saved workspaces remain readable; they simply have no commodity history until a new analysis is run.

## Question support

Ask Seepsight uses deterministic calculations for:
- The month/period with the highest late-delivery rate, shortfall rate, approval delay, invoice discrepancy count/exposure, purchasing spend, or recorded commodity purchase price.
- Supplier-specific month-by-month delivery and approval trends.
- Commodity/product rankings by delivery-risk signal, short units, invoice price-discrepancy exposure, and approval delay.
- Commodity purchase-price seasonality, including the historically lowest/highest recorded buying-price months, weighted by ordered quantity and separated by unit of measure.
- Recurring calendar-month patterns, with at least two years required before describing a pattern as recurring.

Ask Gemini receives the same verified Seepsight answer and result table alongside question-specific company evidence. NVIDIA semantic retrieval and Nemotron reasoning continue to run only after the existing one-time company-owner authorization and server-side NVIDIA key checks.

## Evidence safeguards

- All calculations use the active company's saved analysis only.
- A missing product/commodity mapping is reported as missing; supplier totals are not used as a substitute.
- A one-year peak is not described as seasonality.
- Purchase-price comparisons require dated purchase prices and quantities; mixed units are excluded. If the source has no unit-of-measure field, the result explicitly warns that the unit must be confirmed.
- Historical buying-price patterns are not presented as market benchmarks or proof of harvest/shortage causation. Quality, location, delivery terms, storage and financing costs still need consideration.
- A seasonal correlation does not prove that scarcity caused a supply failure.
- Potential exposure is an amount for review, not a confirmed loss or recovery.
- Missing receipts, dates, or detector coverage are not treated as zero risk.
- BigQuery remains an optional separate read-only enrichment and is not required for this local workspace feature.

## Validation

Run the Python regression suite with:

```bash
python -m unittest discover -s tests -p "test_*.py" -v
```
