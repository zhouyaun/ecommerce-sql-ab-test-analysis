# Data Dictionary — UCI Online Retail II

One row = one invoice line. Period 2009-12-01–2011-12-09, GBP, CC BY 4.0.

| Variable | Type | Definition | Treatment |
|---|---|---|---|
| `Invoice` | str | Invoice number; prefix `C` = cancellation | order key; cancellations excluded from GMV, reported separately |
| `StockCode` | str | Product code (some non-product: postage, fees, adjustments) | non-product codes excluded from GMV |
| `Description` | str | Product name (4,275 missing) | category grouping |
| `Quantity` | int | Units (negative on cancellations/returns) | GMV uses positive valid sales only |
| `InvoiceDate` | datetime | Invoice timestamp | monthly/cohort aggregation |
| `Price` | float GBP | Unit price (6,019 lines ≤ 0) | non-positive excluded from GMV |
| `Customer ID` | float, 22% missing | Customer identifier | customer metrics on identified subset only |
| `Country` | str | Customer country (UK ≈ 85.5% of GMV) | contribution analysis |

Metric definitions: GMV = Σ Quantity×Price over valid sale lines;
AOV = GMV / distinct invoices; net merchandise = GMV + cancelled
merchandise value; repeat rate = identified customers with ≥2 orders /
identified customers. Exact duplicate lines (34,335) are removed as
assumed data errors (see README for the £466k sensitivity).
