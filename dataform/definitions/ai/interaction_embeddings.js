// c360_ai.interaction_embeddings: one embedding per customer interaction, with metadata for
// pre-filtering (interaction type, channel, product department/category, customer channel
// preference). Incremental with retry-on-failure, same pattern as product_embeddings.

const dims = Number((dataform.projectConfig.vars || {}).embed_dims || 768);

publish("interaction_embeddings", {
  type: "incremental",
  schema: "c360_ai",
  tags: ["ai"],
  dependencies: ["corpus_no_contact_pii"],   // PII gate: no embedding if the check fails
  uniqueKey: ["interaction_id"],
  description: "Interaction text embeddings (RETRIEVAL_DOCUMENT) with customer and product metadata",
  bigquery: { clusterBy: ["interaction_type", "department"] },
  assertions: {
    uniqueKey: ["interaction_id"],
    nonNull: ["interaction_id", "master_customer_id", "embedding_dims"],
    rowConditions: [`embedding_dims = ${dims}`],
  },
}).query((ctx) => `
SELECT
  interaction_id,
  interaction_type,
  channel,
  master_customer_id,
  channel_preference,
  sku_id,
  department,
  category,
  order_id,
  created_at,
  rating,
  content,
  embedding,
  ARRAY_LENGTH(embedding) AS embedding_dims,
  CURRENT_TIMESTAMP() AS _embedded_at
FROM AI.GENERATE_EMBEDDING(
  MODEL c360_ai.embedding_model,
  (
    SELECT
      i.interaction_id, i.interaction_type, i.channel, i.master_customer_id,
      d.channel_preference, i.sku_id, p.department, p.category, i.order_id,
      i.created_at, i.rating, i.interaction_text AS content
    FROM ${ctx.ref("customer_interactions")} AS i
    LEFT JOIN ${ctx.ref("product_catalog_rich")} AS p USING (sku_id)
    LEFT JOIN ${ctx.ref("dim_customer_360")} AS d USING (master_customer_id)
    ${ctx.when(ctx.incremental(), `WHERE i.interaction_id NOT IN (SELECT interaction_id FROM ${ctx.self()})`)}
  ),
  STRUCT('RETRIEVAL_DOCUMENT' AS task_type, ${dims} AS output_dimensionality)
)
WHERE status = ''
`);
