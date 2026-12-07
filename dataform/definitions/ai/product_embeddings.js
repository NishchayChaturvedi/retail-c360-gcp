// c360_ai.product_embeddings: one embedding per SKU description, with filterable metadata.
// Incremental: only SKUs not yet embedded are sent to the model, and rows whose embedding
// call failed (non-empty status) are not stored, so the next run retries them.
// Model: c360_ai.embedding_model (endpoint chosen by ./run_phase3.sh models).

const dims = Number((dataform.projectConfig.vars || {}).embed_dims || 768);

publish("product_embeddings", {
  type: "incremental",
  schema: "c360_ai",
  tags: ["ai"],
  dependencies: ["corpus_no_contact_pii"],   // PII gate: no embedding if the check fails
  uniqueKey: ["sku_id"],
  description: "Product description embeddings (RETRIEVAL_DOCUMENT) with department/category/brand metadata",
  bigquery: { clusterBy: ["department", "category"] },
  assertions: {
    uniqueKey: ["sku_id"],
    nonNull: ["sku_id", "embedding_dims"],
    rowConditions: [`embedding_dims = ${dims}`],
  },
}).query((ctx) => `
SELECT
  sku_id,
  product_name,
  department,
  category,
  brand,
  list_price,
  content,
  embedding,
  ARRAY_LENGTH(embedding) AS embedding_dims,
  CURRENT_TIMESTAMP() AS _embedded_at
FROM AI.GENERATE_EMBEDDING(
  MODEL c360_ai.embedding_model,
  (
    SELECT sku_id, product_name, department, category, brand, list_price, description AS content
    FROM ${ctx.ref("product_catalog_rich")}
    ${ctx.when(ctx.incremental(), `WHERE sku_id NOT IN (SELECT sku_id FROM ${ctx.self()})`)}
  ),
  STRUCT('RETRIEVAL_DOCUMENT' AS task_type, ${dims} AS output_dimensionality)
)
WHERE status = ''
`);
