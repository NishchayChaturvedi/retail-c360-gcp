# Roadmap: Retail Customer 360 on GCP

Project `retail-c360-lab` | Region `us-west1` | Repo `NishchayChaturvedi/retail-c360-gcp`

Status key: [x] done and verified | [ ] not started | [~] built, awaiting run

## Phase 1: Structured foundation [x]
Verified 2026-12-07 with `./run_phase1.sh verify`.

- [x] APIs: `bigquery`, `storage`
- [x] Bucket `gs://retail-c360-lab-retail-c360-raw` (uniform access, public access prevention)
- [x] Landing `landing/dt=2026-12-07/`: 4 Parquet files from `src/generate_retail_data.py`
- [x] Bronze `c360_bronze`: crm_customers 10,000 | products 1,000 | orders 40,000 | order_items 100,000
- [x] Silver `c360_silver.customer_identity_map`: 10,000 records -> 8,308 master customers
- [x] Gold `c360_gold.dim_customer_360` 8,308 | `c360_gold.fct_orders` 99,600 (400 CDC resends removed)
- [x] Quality: 0 duplicate lines, 0 unknown channels, 0 lines without product, fct-to-dim reconciliation 0

## Phase 2: Hardening and governance [x]
Verified 2026-12-07 with `./run_phase2.sh masking | benchmark | verify`.

- [x] APIs: `datacatalog`, `bigquerydatapolicy`, `iam`, `iamcredentials`
- [x] Expiration: silver and gold none (0 tables with expiration); bronze 30 days
- [x] Dataform (`dataform/`) owns silver and gold; all assertions pass (`c360_assertions`)
- [x] Taxonomy `c360_pii_taxonomy`: HIGH_PII > PII_EMAIL, PII_PHONE, PII_NAME_ADDRESS, PII_DOB
- [x] 8 columns tagged: 6 in `dim_customer_360`, 2 in `customer_identity_map`
- [x] Finding: data policies (dynamic masking) require a Google Cloud organization; this
      project has none. Column-level security works without one.
- [x] Static masking: `email_masked`, `phone_last4`, `birth_year` built in Dataform
- [x] Test SA `c360-analyst-test`: `c360_gold` READER + Job User, no tag access
- [x] Protection proof (4/4 PASS): engineer reads raw; analyst view masked and consistent;
      analyst denied raw email (403, policy tag); analyst denied bronze (403)
- [x] Identity benchmark: precision 1.0000 | recall 0.9950 | F1 0.9975 |
      false-merge 0.0000% | false-split 0.5009% (8,308 masters vs 8,300 persons)
- [x] Row counts and quality checks unchanged from Phase 1 after the Dataform migration

## Phase 3: AI foundation [x]
Verified 2026-12-07 with `./run_phase3.sh models | corpus | embed | verify`.

- [x] APIs: `aiplatform`, `bigqueryconnection`, `billingbudgets`, `cloudbilling`
- [x] Dataset `c360_ai` (no expiration); connection `us-west1.vertex-ai-conn` -> Vertex AI User
- [x] Budget alert "retail-c360-lab monthly": $20, alerts at 50/90/100%
- [x] Text model `c360_ai.text_model`: `gemini-3.8-flash` on the **global** endpoint
      (not served in us-west1; BigQuery surfaced this as a misleading paid-billing error)
- [x] Embedding model `c360_ai.embedding_model`: `gemini-embedding-001`, **us-west1**, 768 dims.
      `gemini-embedding-2` unavailable: not served in us-west1, and `AI.GENERATE_EMBEDDING`
      rejects the global endpoint ("Invalid table-valued function")
- [x] Corpus: `product_catalog_rich` 1,000 | `customer_interactions` 5,000
      (PRODUCT_REVIEW 2,000, RETURN_NARRATIVE 1,800, SUPPORT_CHAT 1,200); 0 contact-PII rows
- [x] Planted facts: 35 (15 RUNS_SMALL, 10 QUALITY_DEFECT, 10 HIGHLY_RATED), local truth file
- [x] Embeddings: `product_embeddings` 1,000 | `interaction_embeddings` 5,000; all 768 dims;
      PII gate and all embedding assertions pass
- [x] Sanity: top-5 neighbours share category 0.668 vs 0.0504 by chance

## Phase 4: Vector search and grounded answers [ ]
`VECTOR_SEARCH` with metadata pre-filters, vector-index threshold test, grounded answers
from `gemini-3.8-flash` with citations and refusal rules, JSON output for evaluation.

## Phase 5: Predictive models with BigQuery ML [ ]
- Generator update: realistic churn and return signals (recency decay, return-heavy
  segments, seasonality) so models learn real patterns; rebuild Phases 1-4 data
- Churn propensity (boosted trees / logistic regression), 90-day horizon
- Customer lifetime value (boosted tree regressor), 12-month net spend
- Segmentation (k-means on recency, frequency, monetary, return rate)
- Return-risk classifier per order line
- Evaluation: AUC, precision@k, calibration, feature importance (`ML.EVALUATE`,
  `ML.EXPLAIN_PREDICT`); scores published to `c360_gold.customer_scores`

## Phase 6: Multimodal enrichment [ ]
Object table over synthetic product images, Gemini attribute extraction, image
attributes as extra features for the return-risk model.

## Phase 7: Retention agent and evaluation [ ]
ADK agent with 4 read-only, 1 GB-capped tools (profile, churn/CLV scores, interaction
search, product recommendations); golden eval set (DRAFT benchmark).

## Phase 8: UI and operations [ ]
UI choice decided before Phase 4 (see README). Scheduling and deployment on Cloud Run.

## Rebuild
```bash
./run_phase1.sh bronze      # reload bronze from GCS (bronze expires after 30 days)
./run_phase1.sh transform   # Dataform tag core: silver + gold + assertions
./run_phase3.sh embed       # Dataform tag ai: embeddings (incremental, only new rows)
./run_phase2.sh verify
```
