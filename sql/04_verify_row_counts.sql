-- 04_verify_row_counts.sql: row counts across bronze, silver and gold
SELECT layer, table_name, row_count
FROM (
  SELECT 1 AS ord, 'bronze' AS layer, 'crm_customers' AS table_name, COUNT(*) AS row_count FROM c360_bronze.crm_customers
  UNION ALL SELECT 2, 'bronze', 'products', COUNT(*) FROM c360_bronze.products
  UNION ALL SELECT 3, 'bronze', 'orders', COUNT(*) FROM c360_bronze.orders
  UNION ALL SELECT 4, 'bronze', 'order_items', COUNT(*) FROM c360_bronze.order_items
  UNION ALL SELECT 5, 'silver', 'customer_identity_map', COUNT(*) FROM c360_silver.customer_identity_map
  UNION ALL SELECT 6, 'gold', 'dim_customer_360', COUNT(*) FROM c360_gold.dim_customer_360
  UNION ALL SELECT 7, 'gold', 'fct_orders', COUNT(*) FROM c360_gold.fct_orders
)
ORDER BY ord;
