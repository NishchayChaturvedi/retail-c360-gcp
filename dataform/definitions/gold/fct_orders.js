// c360_gold.fct_orders: one row per order line (sale or return), signed so SUM() over any
// slice gives net figures on the transaction date. Sale lines also carry returns booked against
// them later (returned_*_attributed). Cleansing: channel standardization, CDC resend dedupe on
// order_item_id, latest header per order_id. Business date = America/Los_Angeles.

publish("fct_orders", {
  type: "table",
  tags: ["core"],
  schema: "c360_gold",
  description: "Order-line fact, signed for returns; partitioned by order_date, clustered by master_customer_id",
  bigquery: {
    partitionBy: "order_date",
    clusterBy: ["master_customer_id"],
  },
  columns: {
    order_date: "Business date (America/Los_Angeles) of the sale or return transaction",
    master_customer_id: "Resolved customer; NULL for anonymous POS sales",
    net_revenue: "Signed: + sale extended amount, - refund amount",
    gross_margin: "net_revenue - cost_amount (returns restocked at cost)",
    returned_amount_attributed: "Sale lines only: refunds later booked against this line",
  },
  assertions: {
    uniqueKey: ["order_item_id"],
    nonNull: ["order_item_id", "order_id", "order_date", "order_type", "channel", "sku_id", "department"],
    rowConditions: [
      "order_type IN ('SALE', 'ORDER_RETURN')",
      "channel IN ('POS_STORE', 'ECOMMERCE')",
      "net_revenue = sales_amount - return_amount",
      "returned_qty_attributed <= net_units OR order_type = 'ORDER_RETURN'",
      "(order_type = 'ORDER_RETURN') = (returned_order_item_id IS NOT NULL)",
    ],
  },
}).query((ctx) => `
WITH
items AS (
  SELECT *
  FROM ${ctx.ref("order_items")}
  WHERE TRUE
  QUALIFY ROW_NUMBER() OVER (
    PARTITION BY order_item_id ORDER BY source_extracted_at DESC, _ingested_at DESC) = 1
),

orders AS (
  SELECT
    order_id,
    order_type,
    original_order_id,
    customer_id,
    CASE
      WHEN UPPER(TRIM(channel)) IN ('POS_STORE', 'POS', 'STORE') THEN 'POS_STORE'
      WHEN UPPER(TRIM(channel)) IN ('ECOMMERCE', 'ECOM', 'WEB') THEN 'ECOMMERCE'
      ELSE 'UNKNOWN'
    END AS channel,
    channel AS channel_raw,
    store_id,
    order_ts,
    promo_code
  FROM ${ctx.ref("orders")}
  WHERE TRUE
  QUALIFY ROW_NUMBER() OVER (PARTITION BY order_id ORDER BY source_updated_at DESC) = 1
),

returns_by_line AS (
  SELECT
    i.returned_order_item_id,
    SUM(i.quantity) AS returned_qty,
    SUM(CAST(i.extended_amount AS NUMERIC)) AS returned_amount,
    MIN(DATE(o.order_ts, 'America/Los_Angeles')) AS first_return_date
  FROM items AS i
  JOIN orders AS o USING (order_id)
  WHERE o.order_type = 'ORDER_RETURN'
  GROUP BY i.returned_order_item_id
),

lines AS (
  SELECT
    i.order_item_id,
    i.order_id,
    i.line_number,
    o.order_type,
    o.original_order_id,
    i.returned_order_item_id,
    i.return_reason,
    DATE(o.order_ts, 'America/Los_Angeles') AS order_date,
    o.order_ts,
    o.channel,
    o.channel_raw,
    o.store_id,
    o.promo_code,
    o.customer_id AS source_customer_id,
    im.master_customer_id,
    i.sku_id,
    p.department,
    p.category,
    p.brand,
    IF(o.order_type = 'ORDER_RETURN', -1, 1) AS txn_sign,
    i.quantity,
    ROUND(CAST(i.unit_list_price AS NUMERIC) * i.quantity, 2) AS list_amount,
    ROUND(CAST(i.discount_amount AS NUMERIC), 2) AS discount_amount,
    ROUND(CAST(i.extended_amount AS NUMERIC), 2) AS extended_amount,
    ROUND(CAST(p.unit_cost AS NUMERIC) * i.quantity, 2) AS cost_extended,
    r.returned_qty,
    r.returned_amount,
    r.first_return_date
  FROM items AS i
  JOIN orders AS o USING (order_id)
  LEFT JOIN ${ctx.ref("products")} AS p USING (sku_id)
  LEFT JOIN ${ctx.ref("customer_identity_map")} AS im
    ON im.source_customer_id = o.customer_id
  LEFT JOIN returns_by_line AS r
    ON r.returned_order_item_id = i.order_item_id AND o.order_type = 'SALE'
)

SELECT
  order_date,
  order_ts,
  order_item_id,
  order_id,
  line_number,
  order_type,
  original_order_id,
  returned_order_item_id,
  return_reason,
  channel,
  channel_raw,
  store_id,
  promo_code,
  master_customer_id,
  source_customer_id,
  sku_id,
  department,
  category,
  brand,
  txn_sign * quantity AS net_units,
  IF(txn_sign = 1, list_amount, 0) AS gross_sales_amount,        -- at list price
  IF(txn_sign = 1, discount_amount, 0) AS discount_amount,
  IF(txn_sign = 1, extended_amount, 0) AS sales_amount,          -- after discounts
  IF(txn_sign = -1, extended_amount, 0) AS return_amount,
  txn_sign * extended_amount AS net_revenue,
  txn_sign * cost_extended AS cost_amount,
  txn_sign * (extended_amount - cost_extended) AS gross_margin,
  -- cohort view on sale lines: returns booked later against this line
  IFNULL(returned_qty, 0) AS returned_qty_attributed,
  IFNULL(returned_amount, 0) AS returned_amount_attributed,
  IF(txn_sign = 1, extended_amount - IFNULL(returned_amount, 0), NULL) AS net_revenue_after_returns,
  first_return_date,
  CURRENT_TIMESTAMP() AS _built_at
FROM lines
`);
