-- 07_verify_ai.sql: corpus and embedding checks, plus a nearest-neighbour sanity test
WITH
pe AS (SELECT * FROM c360_ai.product_embeddings),
ie AS (SELECT * FROM c360_ai.interaction_embeddings),
ci AS (SELECT * FROM c360_silver.customer_interactions),
-- 50 fixed sample products: share of their 5 nearest neighbours in the same category
q AS (SELECT sku_id, category, embedding FROM pe ORDER BY FARM_FINGERPRINT(sku_id) LIMIT 50),
nn AS (
  SELECT q.sku_id, q.category AS q_cat, p.category AS p_cat,
         ROW_NUMBER() OVER (PARTITION BY q.sku_id
                            ORDER BY ML.DISTANCE(q.embedding, p.embedding, 'COSINE')) AS rn
  FROM q JOIN pe AS p ON p.sku_id != q.sku_id
),
-- chance level: probability two random products share a category
cat_share AS (SELECT COUNT(*) / SUM(COUNT(*)) OVER () AS s FROM pe GROUP BY category),
checks AS (
  SELECT 'corpus: product_catalog_rich rows' AS check_name,
         CAST((SELECT COUNT(*) FROM c360_silver.product_catalog_rich) AS STRING) AS value
  UNION ALL SELECT 'corpus: customer_interactions rows', CAST(COUNT(*) AS STRING) FROM ci
  UNION ALL SELECT CONCAT('corpus: type ', interaction_type), CAST(COUNT(*) AS STRING)
            FROM ci GROUP BY interaction_type
  UNION ALL SELECT 'corpus: rows with @ or phone pattern (expect 0)', CAST(COUNTIF(
              REGEXP_CONTAINS(interaction_text, r'@')
              OR REGEXP_CONTAINS(interaction_text, r'[0-9]{3}[-. )]{1,2}[0-9]{3}[-. ][0-9]{4}')) AS STRING) FROM ci
  UNION ALL SELECT 'embed: product_embeddings rows (expect 1000)', CAST(COUNT(*) AS STRING) FROM pe
  UNION ALL SELECT 'embed: interaction_embeddings rows (expect 5000)', CAST(COUNT(*) AS STRING) FROM ie
  UNION ALL SELECT 'embed: distinct dimensions (products)',
            ARRAY_TO_STRING(ARRAY_AGG(DISTINCT CAST(embedding_dims AS STRING)), ',') FROM pe
  UNION ALL SELECT 'embed: distinct dimensions (interactions)',
            ARRAY_TO_STRING(ARRAY_AGG(DISTINCT CAST(embedding_dims AS STRING)), ',') FROM ie
  UNION ALL SELECT 'sanity: top-5 neighbours in same category',
            CAST(ROUND(AVG(IF(q_cat = p_cat, 1, 0)), 4) AS STRING) FROM nn WHERE rn <= 5
  UNION ALL SELECT 'sanity: same-category rate by chance',
            CAST(ROUND(SUM(s * s), 4) AS STRING) FROM cat_share
)
SELECT * FROM checks ORDER BY check_name;
