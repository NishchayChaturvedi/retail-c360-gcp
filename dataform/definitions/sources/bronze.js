// Bronze tables are loaded by run_phase1.sh (bq load from GCS). Dataform reads them as sources.
["crm_customers", "products", "orders", "order_items"].forEach((name) =>
  declare({
    schema: "c360_bronze",
    name,
    description: `Bronze ${name}: raw Parquet load plus _ingested_at and _source_file`,
  })
);
