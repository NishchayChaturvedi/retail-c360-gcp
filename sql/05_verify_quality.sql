-- 05_verify_quality.sql: identity and revenue checks (one result set)
WITH
idm AS (SELECT * FROM c360_silver.customer_identity_map),
fct AS (SELECT * FROM c360_gold.fct_orders),
dim AS (SELECT * FROM c360_gold.dim_customer_360),
checks AS (
  SELECT 'identity: CRM records' AS check_name, CAST(COUNT(*) AS STRING) AS value FROM idm
  UNION ALL SELECT 'identity: master customers', CAST(COUNT(DISTINCT master_customer_id) AS STRING) FROM idm
  UNION ALL SELECT 'identity: masters with 2+ profiles', CAST(COUNTIF(stitched_profile_count > 1) AS STRING) FROM dim
  UNION ALL SELECT 'identity: ambiguous records (not merged)', CAST(COUNTIF(is_ambiguous) AS STRING) FROM idm
  UNION ALL SELECT 'identity: largest cluster', CAST(MAX(cluster_size) AS STRING) FROM idm
  UNION ALL
  SELECT CONCAT('identity: match_rule ', match_rule), CAST(COUNT(*) AS STRING)
  FROM idm GROUP BY match_rule
  UNION ALL SELECT 'fct: duplicate order_item_id (expect 0)',
    CAST(COUNT(*) - COUNT(DISTINCT order_item_id) AS STRING) FROM fct
  UNION ALL SELECT 'fct: UNKNOWN channel rows (expect 0)', CAST(COUNTIF(channel = 'UNKNOWN') AS STRING) FROM fct
  UNION ALL SELECT 'fct: lines without product (expect 0)', CAST(COUNTIF(department IS NULL) AS STRING) FROM fct
  UNION ALL SELECT 'fct: anonymous lines (no customer)', CAST(COUNTIF(master_customer_id IS NULL) AS STRING) FROM fct
  UNION ALL SELECT 'fct: return orders share', CAST(ROUND(SAFE_DIVIDE(
      COUNT(DISTINCT IF(order_type = 'ORDER_RETURN', order_id, NULL)), COUNT(DISTINCT order_id)), 4) AS STRING) FROM fct
  UNION ALL SELECT 'fct: sales_amount', CAST(SUM(sales_amount) AS STRING) FROM fct
  UNION ALL SELECT 'fct: return_amount', CAST(SUM(return_amount) AS STRING) FROM fct
  UNION ALL SELECT 'fct: net_revenue', CAST(SUM(net_revenue) AS STRING) FROM fct
  UNION ALL SELECT 'fct: gross margin %', CAST(ROUND(SAFE_DIVIDE(SUM(gross_margin), SUM(net_revenue)), 4) AS STRING) FROM fct
  UNION ALL SELECT 'recon: fct identified net_revenue - dim net_spend (expect 0)',
    CAST((SELECT SUM(net_revenue) FROM fct WHERE master_customer_id IS NOT NULL)
         - (SELECT SUM(net_spend) FROM dim) AS STRING)
  UNION ALL
  SELECT CONCAT('dim: channel_preference ', channel_preference), CAST(COUNT(*) AS STRING)
  FROM dim GROUP BY channel_preference
)
SELECT * FROM checks ORDER BY check_name;
