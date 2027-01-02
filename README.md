# E-commerce Sales Analysis with SQL & an A/B Testing Workflow Demo

**What do 1.07M real transactions say about revenue, repeat purchase and
customer concentration — and how should an A/B test be designed and
judged? (The A/B part is a clearly labelled simulation.)**

[中文说明](README.zh-CN.md) · [Data dictionary](DATA_DICTIONARY.md) ·
[Data source & licence](data/README.md)

> Personal learning project by Zhou Yuan (applied statistics student).
> Code and documentation were organised with AI assistance; all numbers
> below come from running the pipeline and were reviewed by the author.
> **The A/B test uses simulated data (seed 42) to demonstrate method —
> it is not a real experiment and not evidence of business impact.**

## Key findings (real transaction data)

| Finding | Value | Caveat |
|---|---|---|
| Valid sale lines / orders | 1,003,224 / 39,519 | After documented cleaning (below) |
| GMV (gross, valid sales) | **£19,643,453** | Excludes cancellations; net of cancelled merchandise £18,927,027 |
| Average order value | £497.06 | Wholesale-heavy retailer — not comparable to B2C AOV |
| Repeat purchase rate | **72.3%** | Among identified customers only (22% of lines lack Customer ID) |
| Top 10% of customers | **63.9%** of identified GMV | Concentration risk; identified-customer subset |
| RFM "Champions" | 68.6% of GMV | Rule-based segments, thresholds are analyst choices |
| UK share | 85.5% of GMV | Single-country dominance |
| Exact duplicates removed | 34,335 lines | Keeping them would inflate GMV by ≈ £466k |

![Monthly GMV](outputs/monthly_gmv.svg)
![RFM segments](outputs/rfm_segments.svg)

## Data

- UCI *Online Retail II*: 1,067,371 invoice lines, UK-based online
  giftware retailer, 2009-12-01 to 2011-12-09, GBP.
  DOI [10.24432/C5CG6D](https://doi.org/10.24432/C5CG6D), CC BY 4.0.
  Many customers are **wholesalers** (high AOV, almost no Saturday
  orders) — do not read this as ordinary consumer e-commerce.
- Raw data (~43.5 MB) and the generated SQLite database are not
  committed; `src/download_data.py` fetches and checksums them.
- Cleaning audit ([`outputs/cleaning_audit.csv`](outputs/cleaning_audit.csv)):
  exact duplicates removed (34,335); cancellations (invoice prefix `C`,
  19,104 lines), negative quantities, non-positive prices and
  non-product codes (postage/fees/adjustments) excluded from the GMV
  definition but reported separately; missing Customer ID on 22.0% of
  lines, so all customer-level metrics cover identified customers only.
  Exact-duplicate removal assumes identical lines are data errors, not
  genuine repeat purchases of the same SKU on one invoice — a stated
  assumption, quantified above (£466k GMV difference).

## Methods

- Python + SQLite pipeline; twelve SQL queries in
  [`sql/queries.sql`](sql/queries.sql) using CTEs, JOINs and window
  functions: monthly GMV/AOV, repeat purchase, cohort retention, RFM,
  customer concentration, country/category contribution, cancellations,
  weekday pattern. Each query's output is committed under `outputs/`.
- Definitions are explicit: GMV = sum(Quantity × Price) over valid sale
  lines; AOV = GMV / distinct invoices; repeat rate = identified
  customers with ≥ 2 orders / identified customers.

### A/B testing workflow (simulated data — method demo only)

Scenario: free-shipping progress bar on the cart page.

- Design: baseline conversion 8.0%, MDE +0.8 pp, α = 0.05 two-sided,
  power 0.80 → required **18,872 users/group**; planned 20,000/group,
  50/50 user-level randomisation.
- Randomisation checks: realised split 19,853 / 20,147, SRM χ² p = 0.142;
  covariate SMDs < 0.1.
- Primary metric: conversion 7.90% → 8.70%, difference **+0.80 pp**
  (95% CI +0.26 to +1.34, p = 0.0038).
- Guardrails: revenue/user difference CI [+£0.23, +£0.81]; cancellation
  rate difference +0.77 pp (95% CI −0.54 to **+2.09**), which breaches
  the pre-specified +1.0 pp non-inferiority margin.
- **Decision under the pre-specified rule: do not ship / keep testing**,
  despite the significant primary metric. In a simulation this only
  demonstrates the decision logic; the "lift" reflects the assumed
  true effect used to generate the data.

## Limitations

- **Wholesale, single retailer, 2009–2011:** levels (AOV, repeat rate)
  do not generalise to modern B2C e-commerce.
- **Missing Customer ID (22% of lines):** customer metrics may be biased
  if unidentified orders differ systematically (e.g. guest/one-off).
- **Cohort right-censoring:** later cohorts have less follow-up time, so
  their retention is mechanically lower; compare cohorts at equal age.
- **RFM thresholds are conventions,** not validated value segments;
  segment shares move if cut-offs change.
- **A/B simulation:** normal-approximation power/CI formulas, no
  peeking/sequential correction, no interference or novelty effects,
  revenue-per-user CI uses a normal approximation on skewed data.
  A real test also needs logging QA, exposure definition and a
  pre-registered analysis plan.
- Currency is nominal GBP over 2009–2011; no inflation adjustment.

## Reproduce

```bash
pip install -r requirements.txt   # Python >= 3.10
python src/download_data.py       # fetch + checksum raw data (or let analysis.py do it)
python src/analysis.py            # ~70 s; builds SQLite DB, runs SQL, writes outputs/
python -m unittest discover -s tests
```

A/B simulation seed is fixed (42). Expected headline outputs: GMV
£19,643,453, orders 39,519, A/B decision "do not ship (simulation)".

## Repository layout

```
data/README.md          provenance, licence, checksum
DATA_DICTIONARY.md      fields, metric definitions, cleaning rules
sql/queries.sql         twelve analysis queries (CTEs / window functions)
src/download_data.py    fetch raw data with verification
src/analysis.py         cleaning, SQLite build, SQL execution, figures
src/ab_test.py          simulated A/B workflow (labelled simulation)
outputs/                result tables, figures, summary.json
tests/test_smoke.py     checks headline numbers and simulation labelling
```

## Licence

Code and documentation: MIT (see `LICENSE`). Dataset: CC BY 4.0,
Chen (2012), UCI Machine Learning Repository.
