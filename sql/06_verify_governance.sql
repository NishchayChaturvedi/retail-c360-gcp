-- 06_verify_governance.sql: policy tags on PII columns, expiration settings by layer
WITH
tagged AS (
  SELECT table_schema, table_name, column_name, ARRAY_TO_STRING(policy_tags, ',') AS tags
  FROM c360_silver.INFORMATION_SCHEMA.COLUMN_FIELD_PATHS
  WHERE ARRAY_LENGTH(policy_tags) > 0
  UNION ALL
  SELECT table_schema, table_name, column_name, ARRAY_TO_STRING(policy_tags, ',')
  FROM c360_gold.INFORMATION_SCHEMA.COLUMN_FIELD_PATHS
  WHERE ARRAY_LENGTH(policy_tags) > 0
),
table_expiry AS (
  SELECT table_schema, table_name FROM c360_silver.INFORMATION_SCHEMA.TABLE_OPTIONS
  WHERE option_name = 'expiration_timestamp'
  UNION ALL
  SELECT table_schema, table_name FROM c360_gold.INFORMATION_SCHEMA.TABLE_OPTIONS
  WHERE option_name = 'expiration_timestamp'
),
dataset_ttl AS (
  SELECT schema_name, option_value
  FROM `region-us-west1`.INFORMATION_SCHEMA.SCHEMATA_OPTIONS
  WHERE option_name = 'default_table_expiration_days'
    AND schema_name IN ('c360_bronze', 'c360_silver', 'c360_gold', 'c360_assertions')
)
SELECT 'tagged column' AS check_name, CONCAT(table_schema, '.', table_name, '.', column_name) AS value
FROM tagged
UNION ALL
SELECT 'tagged columns total (expect 8)', CAST(COUNT(*) AS STRING) FROM tagged
UNION ALL
SELECT 'silver/gold tables with expiration (expect 0)', CAST(COUNT(*) AS STRING) FROM table_expiry
UNION ALL
SELECT CONCAT('dataset default TTL days: ', schema_name), option_value FROM dataset_ttl
ORDER BY check_name, value;
