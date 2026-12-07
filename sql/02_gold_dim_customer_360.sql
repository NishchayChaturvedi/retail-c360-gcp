-- =============================================================================
-- 02_gold_dim_customer_360.sql
-- c360_gold.dim_customer_360: one row per master_customer_id.
--
-- Attribute survivorship (field by field, first non-null wins):
--   loyalty-member records first, then most recently updated record.
-- Purchase metrics come from c360_gold.fct_orders so revenue logic lives in one
-- place. Run order: 01 -> 03 -> 02 (run_phase1.sh handles this).
--
--   lifetime_orders    distinct SALE orders
--   sales_amount       after discounts, before returns
--   net_spend          sales_amount - return_amount
--   return_rate        return_amount / sales_amount (value-based)
--   channel_preference >= 70% of sale orders in one channel, else OMNICHANNEL
-- =============================================================================
CREATE OR REPLACE TABLE c360_gold.dim_customer_360
CLUSTER BY master_customer_id
OPTIONS (description = 'Customer 360: golden attributes, stitched identity count, purchase and return behavior')
AS
WITH
profiles AS (
  SELECT
    im.master_customer_id,
    im.match_rule,
    im.is_ambiguous,
    im.loyalty_id_norm,
    im.email_norm,
    im.phone_norm,
    c.source_system,
    NULLIF(INITCAP(TRIM(c.first_name)), '') AS first_name,
    NULLIF(INITCAP(TRIM(c.last_name)), '') AS last_name,
    c.address_line1,
    c.city,
    c.state,
    c.postal_code,
    c.birth_date,
    c.marketing_opt_in,
    c.created_at,
    c.updated_at,
    -- survivorship rank: loyalty records first, then freshest
    (im.loyalty_id_norm IS NULL) AS sort_not_member
  FROM c360_silver.customer_identity_map AS im
  JOIN c360_bronze.crm_customers AS c
    ON c.customer_id = im.source_customer_id
),

golden AS (
  SELECT
    master_customer_id,
    ARRAY_AGG(first_name IGNORE NULLS ORDER BY sort_not_member, updated_at DESC LIMIT 1)[SAFE_OFFSET(0)] AS first_name,
    ARRAY_AGG(last_name IGNORE NULLS ORDER BY sort_not_member, updated_at DESC LIMIT 1)[SAFE_OFFSET(0)] AS last_name,
    ARRAY_AGG(email_norm IGNORE NULLS ORDER BY sort_not_member, updated_at DESC LIMIT 1)[SAFE_OFFSET(0)] AS email,
    ARRAY_AGG(phone_norm IGNORE NULLS ORDER BY sort_not_member, updated_at DESC LIMIT 1)[SAFE_OFFSET(0)] AS phone,
    ARRAY_AGG(loyalty_id_norm IGNORE NULLS ORDER BY updated_at DESC LIMIT 1)[SAFE_OFFSET(0)] AS loyalty_id,
    ARRAY_AGG(STRUCT(address_line1, city, state, postal_code)
              ORDER BY sort_not_member, updated_at DESC LIMIT 1)[OFFSET(0)] AS address,
    ARRAY_AGG(birth_date IGNORE NULLS ORDER BY sort_not_member, updated_at DESC LIMIT 1)[SAFE_OFFSET(0)] AS birth_date,
    -- consent: most recent record wins, regardless of source
    ARRAY_AGG(marketing_opt_in IGNORE NULLS ORDER BY updated_at DESC LIMIT 1)[SAFE_OFFSET(0)] AS marketing_opt_in,
    COUNT(*) AS stitched_profile_count,
    COUNT(DISTINCT loyalty_id_norm) AS loyalty_id_count,
    ARRAY_AGG(DISTINCT source_system ORDER BY source_system) AS source_systems,
    ARRAY_AGG(DISTINCT match_rule ORDER BY match_rule) AS match_rules,
    LOGICAL_OR(loyalty_id_norm IS NOT NULL) AS is_loyalty_member,
    LOGICAL_OR(is_ambiguous) AS has_ambiguous_link,
    MIN(created_at) AS first_seen_at
  FROM profiles
  GROUP BY master_customer_id
),

purchases AS (
  SELECT
    master_customer_id,
    COUNT(DISTINCT IF(order_type = 'SALE', order_id, NULL)) AS lifetime_orders,
    COUNT(DISTINCT IF(order_type = 'SALE' AND channel = 'POS_STORE', order_id, NULL)) AS store_orders,
    COUNT(DISTINCT IF(order_type = 'SALE' AND channel = 'ECOMMERCE', order_id, NULL)) AS ecommerce_orders,
    COUNT(DISTINCT IF(order_type = 'ORDER_RETURN', order_id, NULL)) AS lifetime_returns,
    SUM(sales_amount) AS sales_amount,
    SUM(discount_amount) AS discount_amount,
    SUM(return_amount) AS return_amount,
    SUM(net_revenue) AS net_spend,
    SUM(gross_margin) AS net_gross_margin,
    MIN(IF(order_type = 'SALE', order_date, NULL)) AS first_order_date,
    MAX(IF(order_type = 'SALE', order_date, NULL)) AS last_order_date
  FROM c360_gold.fct_orders
  WHERE master_customer_id IS NOT NULL
  GROUP BY master_customer_id
),

as_of AS (
  SELECT MAX(order_date) AS as_of_date FROM c360_gold.fct_orders
)

SELECT
  g.master_customer_id,
  g.first_name,
  g.last_name,
  g.email,
  g.phone,
  g.loyalty_id,
  g.is_loyalty_member,
  g.address.address_line1,
  g.address.city,
  g.address.state,
  g.address.postal_code,
  g.birth_date,
  g.marketing_opt_in,
  g.stitched_profile_count,
  g.loyalty_id_count,
  g.source_systems,
  g.match_rules,
  g.has_ambiguous_link,
  g.first_seen_at,
  IFNULL(p.lifetime_orders, 0) AS lifetime_orders,
  IFNULL(p.store_orders, 0) AS store_orders,
  IFNULL(p.ecommerce_orders, 0) AS ecommerce_orders,
  IFNULL(p.lifetime_returns, 0) AS lifetime_returns,
  CASE
    WHEN IFNULL(p.lifetime_orders, 0) = 0 THEN 'NO_PURCHASES'
    WHEN SAFE_DIVIDE(p.store_orders, p.lifetime_orders) >= 0.7 THEN 'POS_STORE'
    WHEN SAFE_DIVIDE(p.ecommerce_orders, p.lifetime_orders) >= 0.7 THEN 'ECOMMERCE'
    ELSE 'OMNICHANNEL'
  END AS channel_preference,
  IFNULL(p.sales_amount, 0) AS sales_amount,
  IFNULL(p.discount_amount, 0) AS discount_amount,
  IFNULL(p.return_amount, 0) AS return_amount,
  IFNULL(p.net_spend, 0) AS net_spend,
  IFNULL(p.net_gross_margin, 0) AS net_gross_margin,
  ROUND(SAFE_DIVIDE(p.return_amount, p.sales_amount), 4) AS return_rate,
  p.first_order_date,
  p.last_order_date,
  DATE_DIFF(a.as_of_date, p.last_order_date, DAY) AS days_since_last_order,
  CURRENT_TIMESTAMP() AS _built_at
FROM golden AS g
CROSS JOIN as_of AS a
LEFT JOIN purchases AS p USING (master_customer_id);
