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

## Phase 3: AI foundation [~]
Run `./run_phase3.sh setup | budget | models | corpus | embed | verify`, then record results.

- [~] APIs: `aiplatform`, `bigqueryconnection`, `billingbudgets`, `cloudbilling`
- [~] Dataset `c360_ai` (no expiration): remote models + embeddings
- [~] Connection `us-west1.vertex-ai-conn`; its service account -> Vertex AI User
- [x] Budget alert "retail-c360-lab monthly": $20, alerts at 50/90/100% (created 2026-12-07)
- [x] Dataset `c360_ai`, connection `us-west1.vertex-ai-conn`, Vertex AI User grant (2026-12-07)
- [x] Finding: `gemini-3.8-flash` is not served in us-west1 (direct call: 404) but answers on
      the global endpoint. BigQuery reported the regional failure as "Access requires an
      eligible paid billing account in a supported region" even though billing is paid and
      linked. Smoke test now tries global first, then regional.
- [~] Models (smoke-tested in us-west1): text = pending, embedding = pending, 768 dims
- [~] Corpus: `c360_silver.product_catalog_rich` (1,000), `customer_interactions` (5,000)
- [~] Planted facts: 15 RUNS_SMALL, 10 QUALITY_DEFECT, 10 HIGHLY_RATED (local truth file)
- [~] Embeddings: `c360_ai.product_embeddings`, `c360_ai.interaction_embeddings` (Dataform, tag ai)
- [~] Verify: counts, dimensions, PII check, nearest-neighbour sanity vs chance

## Phase 4: Vector search and grounded answers [ ]
Brute-force `VECTOR_SEARCH` (below vector-index minimum at this scale), grounded answers with
citations and refusal rules.

## Phase 5: Multimodal enrichment [ ]
Object table over synthetic product images, Gemini attribute extraction, defect SKUs with
planted higher return rates.

## Phase 6: Retention agent and evaluation [ ]
ADK agent with 3 read-only, 1 GB-capped BigQuery tools; golden eval set (DRAFT benchmark).

## Phase 7: UI [ ]

## Rebuild
```bash
./run_phase1.sh bronze      # reload bronze from GCS (bronze expires after 30 days)
./run_phase1.sh transform   # Dataform tag core: silver + gold + assertions
./run_phase3.sh embed       # Dataform tag ai: embeddings (incremental, only new rows)
./run_phase2.sh verify
```
