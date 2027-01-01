-- =====================================================================
-- E-commerce sales analysis on UCI Online Retail II (SQLite dialect)
-- Tables built by src/analysis.py:
--   transactions_clean : one row per invoice line, with cleaning flags
--       is_cancelled   Invoice starts with 'C'
--       is_nonproduct  postage / fees / manual adjustments / gift cards...
--       is_valid_sale  NOT cancelled AND quantity > 0 AND price > 0
--                      AND NOT is_nonproduct   (merchandise GMV basis)
--       amount         quantity * price (GBP, signed)
--   dim_product        stock_code -> description, keyword category
--   dim_customer       customer_id -> home country, first/last order
-- Each query is introduced by a "-- name: <id>" marker; analysis.py
-- parses this file, runs every query and writes outputs/<id>.csv.
-- =====================================================================

-- name: monthly_gmv
-- Monthly GMV / orders / AOV with MoM, YoY and 3-month rolling mean
-- (CTE + LAG / rolling window functions). Dec-2011 is a partial month
-- (data end 2011-12-09) and must not be compared naively.
WITH monthly AS (
    SELECT strftime('%Y-%m', invoice_date)          AS month,
           COUNT(DISTINCT invoice)                  AS orders,
           COUNT(DISTINCT customer_id)              AS active_customers,
           SUM(quantity)                            AS units,
           ROUND(SUM(amount), 2)                    AS gmv_gbp
    FROM transactions_clean
    WHERE is_valid_sale = 1
    GROUP BY month
)
SELECT month,
       orders,
       active_customers,
       units,
       gmv_gbp,
       ROUND(gmv_gbp / orders, 2)                                  AS aov_gbp,
       ROUND(100.0 * (gmv_gbp - LAG(gmv_gbp) OVER w)
             / LAG(gmv_gbp) OVER w, 1)                             AS gmv_mom_pct,
       ROUND(100.0 * (gmv_gbp - LAG(gmv_gbp, 12) OVER w)
             / LAG(gmv_gbp, 12) OVER w, 1)                         AS gmv_yoy_pct,
       ROUND(AVG(gmv_gbp) OVER (ORDER BY month
             ROWS BETWEEN 2 PRECEDING AND CURRENT ROW), 2)         AS gmv_3m_rolling_avg
FROM monthly
WINDOW w AS (ORDER BY month)
ORDER BY month;

-- name: overall_kpi
-- Headline KPIs on the valid-sale basis; cancellation amount kept apart.
SELECT
    (SELECT COUNT(*) FROM transactions_clean)                      AS lines_after_dedup,
    (SELECT COUNT(*) FROM transactions_clean
      WHERE is_valid_sale = 1)                                     AS valid_sale_lines,
    COUNT(DISTINCT invoice)                                        AS orders,
    COUNT(DISTINCT customer_id)                                    AS identified_customers,
    ROUND(SUM(amount), 2)                                          AS gmv_gbp,
    ROUND(SUM(amount) / COUNT(DISTINCT invoice), 2)                AS aov_gbp,
    ROUND(AVG(quantity), 2)                                        AS avg_units_per_line,
    (SELECT ROUND(SUM(amount), 2) FROM transactions_clean
      WHERE is_cancelled = 1 AND is_nonproduct = 0)                AS cancelled_merchandise_gbp,
    (SELECT COUNT(DISTINCT invoice) FROM transactions_clean
      WHERE is_cancelled = 1)                                      AS cancelled_invoices,
    ROUND(SUM(amount) + (SELECT SUM(amount) FROM transactions_clean
      WHERE is_cancelled = 1 AND is_nonproduct = 0), 2)            AS net_merchandise_gbp
FROM transactions_clean
WHERE is_valid_sale = 1;

-- name: repeat_purchase
-- Repeat-purchase structure among identified customers (missing
-- Customer ID rows stay in GMV but cannot enter customer metrics).
WITH per_customer AS (
    SELECT customer_id,
           COUNT(DISTINCT invoice) AS orders,
           SUM(amount)             AS spend_gbp
    FROM transactions_clean
    WHERE is_valid_sale = 1 AND customer_id IS NOT NULL
    GROUP BY customer_id
)
SELECT CASE WHEN orders = 1 THEN '1 order'
            WHEN orders = 2 THEN '2 orders'
            WHEN orders BETWEEN 3 AND 5 THEN '3-5 orders'
            WHEN orders BETWEEN 6 AND 10 THEN '6-10 orders'
            ELSE '11+ orders' END                                  AS order_band,
       COUNT(*)                                                    AS customers,
       ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 1)          AS customer_share_pct,
       ROUND(SUM(spend_gbp), 2)                                    AS gmv_gbp,
       ROUND(100.0 * SUM(spend_gbp) / SUM(SUM(spend_gbp)) OVER (), 1)
                                                                   AS gmv_share_pct
FROM per_customer
GROUP BY order_band
ORDER BY MIN(orders);

-- name: cohort_retention
-- First-order-month cohorts: share of the cohort ordering again in
-- month +1 / +3 / +6 / +12 (self-JOIN on customer order months).
WITH customer_months AS (
    SELECT DISTINCT customer_id, strftime('%Y-%m', invoice_date) AS month
    FROM transactions_clean
    WHERE is_valid_sale = 1 AND customer_id IS NOT NULL
),
cohort AS (
    SELECT customer_id, MIN(month) AS cohort_month
    FROM customer_months GROUP BY customer_id
),
activity AS (
    SELECT c.cohort_month,
           c.customer_id,
           CAST((strftime('%Y', cm.month || '-01')
                 - strftime('%Y', c.cohort_month || '-01')) * 12
                + (strftime('%m', cm.month || '-01')
                   - strftime('%m', c.cohort_month || '-01')) AS INTEGER)
                                                                   AS month_offset
    FROM cohort c
    JOIN customer_months cm ON cm.customer_id = c.customer_id
)
SELECT cohort_month,
       COUNT(DISTINCT customer_id)                                 AS cohort_customers,
       ROUND(100.0 * COUNT(DISTINCT CASE WHEN month_offset = 1
             THEN customer_id END) / COUNT(DISTINCT customer_id), 1)
                                                                   AS retained_m1_pct,
       ROUND(100.0 * COUNT(DISTINCT CASE WHEN month_offset = 3
             THEN customer_id END) / COUNT(DISTINCT customer_id), 1)
                                                                   AS retained_m3_pct,
       ROUND(100.0 * COUNT(DISTINCT CASE WHEN month_offset = 6
             THEN customer_id END) / COUNT(DISTINCT customer_id), 1)
                                                                   AS retained_m6_pct,
       ROUND(100.0 * COUNT(DISTINCT CASE WHEN month_offset = 12
             THEN customer_id END) / COUNT(DISTINCT customer_id), 1)
                                                                   AS retained_m12_pct
FROM activity
GROUP BY cohort_month
ORDER BY cohort_month;

-- name: new_vs_returning
-- Monthly GMV split: customers in their first-ever order month vs
-- returning customers, plus unidentified (missing Customer ID) GMV.
WITH first_month AS (
    SELECT customer_id, MIN(strftime('%Y-%m', invoice_date)) AS first_month
    FROM transactions_clean
    WHERE is_valid_sale = 1 AND customer_id IS NOT NULL
    GROUP BY customer_id
),
labelled AS (
    SELECT strftime('%Y-%m', t.invoice_date) AS month,
           CASE WHEN t.customer_id IS NULL THEN 'unidentified'
                WHEN strftime('%Y-%m', t.invoice_date) = f.first_month
                     THEN 'new'
                ELSE 'returning' END         AS customer_type,
           t.amount
    FROM transactions_clean t
    LEFT JOIN first_month f ON f.customer_id = t.customer_id
    WHERE t.is_valid_sale = 1
)
SELECT month,
       ROUND(SUM(CASE WHEN customer_type = 'new' THEN amount ELSE 0 END), 2)
                                                                   AS new_gmv_gbp,
       ROUND(SUM(CASE WHEN customer_type = 'returning' THEN amount ELSE 0 END), 2)
                                                                   AS returning_gmv_gbp,
       ROUND(SUM(CASE WHEN customer_type = 'unidentified' THEN amount ELSE 0 END), 2)
                                                                   AS unidentified_gmv_gbp,
       ROUND(100.0 * SUM(CASE WHEN customer_type = 'returning' THEN amount ELSE 0 END)
             / SUM(amount), 1)                                     AS returning_share_pct
FROM labelled
GROUP BY month
ORDER BY month;

-- name: rfm_segments
-- RFM scoring with NTILE(5) quintiles (reference date = day after the
-- last transaction) and a rule-based segment label. JOIN to
-- dim_customer adds each segment's modal home country.
WITH rfm AS (
    SELECT customer_id,
           CAST(julianday((SELECT date(MAX(invoice_date), '+1 day')
                           FROM transactions_clean
                           WHERE is_valid_sale = 1))
                - julianday(MAX(invoice_date)) AS INTEGER)         AS recency_days,
           COUNT(DISTINCT invoice)                                 AS frequency,
           ROUND(SUM(amount), 2)                                   AS monetary_gbp
    FROM transactions_clean
    WHERE is_valid_sale = 1 AND customer_id IS NOT NULL
    GROUP BY customer_id
),
scored AS (
    SELECT *,
           6 - NTILE(5) OVER (ORDER BY recency_days)               AS r_score,
           NTILE(5) OVER (ORDER BY frequency, monetary_gbp)        AS f_score,
           NTILE(5) OVER (ORDER BY monetary_gbp)                   AS m_score
    FROM rfm
),
segmented AS (
    SELECT s.*,
           d.home_country,
           CASE
               WHEN r_score >= 4 AND f_score >= 4 AND m_score >= 4
                    THEN 'Champions 核心高价值'
               WHEN f_score >= 4 AND m_score >= 3
                    THEN 'Loyal 高频忠诚'
               WHEN r_score >= 4 AND f_score <= 2
                    THEN 'New / Promising 新客潜力'
               WHEN r_score <= 2 AND f_score >= 3
                    THEN 'At Risk 高频流失风险'
               WHEN r_score <= 2 AND f_score <= 2
                    THEN 'Hibernating 沉睡低频'
               ELSE 'Regular 一般客户'
           END                                                     AS segment
    FROM scored s
    JOIN dim_customer d ON d.customer_id = s.customer_id
)
SELECT segment,
       COUNT(*)                                                    AS customers,
       ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 1)          AS customer_share_pct,
       ROUND(AVG(recency_days), 1)                                 AS avg_recency_days,
       ROUND(AVG(frequency), 2)                                    AS avg_frequency,
       ROUND(AVG(monetary_gbp), 2)                                 AS avg_monetary_gbp,
       ROUND(SUM(monetary_gbp), 2)                                 AS total_monetary_gbp,
       ROUND(100.0 * SUM(monetary_gbp) / SUM(SUM(monetary_gbp)) OVER (), 1)
                                                                   AS monetary_share_pct
FROM segmented
GROUP BY segment
ORDER BY total_monetary_gbp DESC;

-- name: customer_concentration
-- Spend concentration: customer deciles by total spend (NTILE window),
-- cumulative GMV share -- a Lorenz-style summary in pure SQL.
WITH per_customer AS (
    SELECT customer_id, SUM(amount) AS spend_gbp
    FROM transactions_clean
    WHERE is_valid_sale = 1 AND customer_id IS NOT NULL
    GROUP BY customer_id
),
deciles AS (
    SELECT spend_gbp,
           NTILE(10) OVER (ORDER BY spend_gbp DESC) AS spend_decile
    FROM per_customer
),
agg AS (
    SELECT spend_decile,
           COUNT(*)              AS customers,
           SUM(spend_gbp)        AS gmv_gbp
    FROM deciles GROUP BY spend_decile
)
SELECT spend_decile,
       customers,
       ROUND(gmv_gbp, 2)                                           AS gmv_gbp,
       ROUND(100.0 * gmv_gbp / SUM(gmv_gbp) OVER (), 1)           AS gmv_share_pct,
       ROUND(100.0 * SUM(gmv_gbp) OVER (ORDER BY spend_decile)
             / SUM(gmv_gbp) OVER (), 1)                            AS cumulative_gmv_share_pct
FROM agg
ORDER BY spend_decile;

-- name: country_contribution
-- Country contribution with RANK and cumulative share (window over
-- aggregated rows). The retailer is UK-based; many buyers are wholesalers.
WITH by_country AS (
    SELECT country,
           COUNT(DISTINCT invoice)     AS orders,
           COUNT(DISTINCT customer_id) AS customers,
           SUM(amount)                 AS gmv_gbp
    FROM transactions_clean
    WHERE is_valid_sale = 1
    GROUP BY country
)
SELECT RANK() OVER (ORDER BY gmv_gbp DESC)                         AS gmv_rank,
       country,
       orders,
       customers,
       ROUND(gmv_gbp, 2)                                           AS gmv_gbp,
       ROUND(gmv_gbp / orders, 2)                                  AS aov_gbp,
       ROUND(100.0 * gmv_gbp / SUM(gmv_gbp) OVER (), 2)            AS gmv_share_pct,
       ROUND(100.0 * SUM(gmv_gbp) OVER (ORDER BY gmv_gbp DESC)
             / SUM(gmv_gbp) OVER (), 2)                            AS cumulative_share_pct
FROM by_country
ORDER BY gmv_gbp DESC;

-- name: category_contribution
-- Coarse keyword category (the source has no category field; rules are
-- documented in src/analysis.py and the README -- treat as heuristic).
-- Fact JOIN dim_product, then share + cumulative share windows.
WITH by_category AS (
    SELECT p.category,
           COUNT(DISTINCT t.invoice) AS orders,
           SUM(t.quantity)           AS units,
           SUM(t.amount)             AS gmv_gbp
    FROM transactions_clean t
    JOIN dim_product p ON p.stock_code = t.stock_code
    WHERE t.is_valid_sale = 1
    GROUP BY p.category
)
SELECT category,
       orders,
       units,
       ROUND(gmv_gbp, 2)                                           AS gmv_gbp,
       ROUND(100.0 * gmv_gbp / SUM(gmv_gbp) OVER (), 1)            AS gmv_share_pct,
       ROUND(100.0 * SUM(gmv_gbp) OVER (ORDER BY gmv_gbp DESC)
             / SUM(gmv_gbp) OVER (), 1)                            AS cumulative_share_pct
FROM by_category
ORDER BY gmv_gbp DESC;

-- name: top_products
-- Top 20 SKUs by GMV (JOIN dim_product for the modal description),
-- with share of total GMV.
WITH by_product AS (
    SELECT t.stock_code,
           p.description,
           p.category,
           SUM(t.quantity)           AS units,
           COUNT(DISTINCT t.invoice) AS orders,
           SUM(t.amount)             AS gmv_gbp
    FROM transactions_clean t
    JOIN dim_product p ON p.stock_code = t.stock_code
    WHERE t.is_valid_sale = 1
    GROUP BY t.stock_code, p.description, p.category
)
SELECT RANK() OVER (ORDER BY gmv_gbp DESC)                         AS gmv_rank,
       stock_code,
       description,
       category,
       units,
       orders,
       ROUND(gmv_gbp, 2)                                           AS gmv_gbp,
       ROUND(100.0 * gmv_gbp / SUM(gmv_gbp) OVER (), 2)            AS gmv_share_pct
FROM by_product
ORDER BY gmv_gbp DESC
LIMIT 20;

-- name: cancellation_monthly
-- Cancellations / returns: 'C' invoices and negative-quantity lines.
-- Cancelled merchandise amount is negative; the rate uses invoice
-- counts (cancelled invoices / all invoices that month).
WITH monthly AS (
    SELECT strftime('%Y-%m', invoice_date) AS month,
           COUNT(DISTINCT CASE WHEN is_valid_sale = 1 THEN invoice END)
                                                                   AS valid_orders,
           COUNT(DISTINCT CASE WHEN is_cancelled = 1 THEN invoice END)
                                                                   AS cancelled_invoices,
           SUM(CASE WHEN is_cancelled = 1 AND is_nonproduct = 0
                    THEN amount ELSE 0 END)                        AS cancelled_merchandise_gbp,
           SUM(CASE WHEN is_valid_sale = 1 THEN amount ELSE 0 END) AS gmv_gbp
    FROM transactions_clean
    GROUP BY month
)
SELECT month,
       valid_orders,
       cancelled_invoices,
       ROUND(100.0 * cancelled_invoices
             / (valid_orders + cancelled_invoices), 2)             AS cancelled_invoice_rate_pct,
       ROUND(cancelled_merchandise_gbp, 2)                         AS cancelled_merchandise_gbp,
       ROUND(-100.0 * cancelled_merchandise_gbp / gmv_gbp, 2)      AS cancelled_amount_vs_gmv_pct,
       ROUND(gmv_gbp + cancelled_merchandise_gbp, 2)               AS net_merchandise_gbp
FROM monthly
ORDER BY month;

-- name: weekday_pattern
-- Weekday pattern of valid orders (strftime %w: 0 = Sunday).
SELECT CASE strftime('%w', invoice_date)
           WHEN '0' THEN 'Sun 周日' WHEN '1' THEN 'Mon 周一'
           WHEN '2' THEN 'Tue 周二' WHEN '3' THEN 'Wed 周三'
           WHEN '4' THEN 'Thu 周四' WHEN '5' THEN 'Fri 周五'
           ELSE 'Sat 周六' END                                     AS weekday,
       COUNT(DISTINCT invoice)                                     AS orders,
       ROUND(SUM(amount), 2)                                       AS gmv_gbp,
       ROUND(SUM(amount) / COUNT(DISTINCT invoice), 2)             AS aov_gbp
FROM transactions_clean
WHERE is_valid_sale = 1
GROUP BY strftime('%w', invoice_date)
ORDER BY CAST(strftime('%w', invoice_date) AS INTEGER);
