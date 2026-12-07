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

## Phase 2: Hardening and governance [~]
Run `./run_phase2.sh all`, then record results here.

- [~] APIs: `datacatalog`, `bigquerydatapolicy`, `iam`, `iamcredentials`
- [~] Expiration: silver and gold default TTL removed; bronze keeps 30 days (rebuildable from GCS)
- [~] Dataform (`dataform/`) owns silver and gold; assertions in `c360_assertions`
- [x] Taxonomy `c360_pii_taxonomy` created: HIGH_PII > PII_EMAIL, PII_PHONE, PII_NAME_ADDRESS, PII_DOB
- [x] Dataform run: all tables built, all assertions passed (2026-12-07, before tags)
- [x] Finding: data policies (dynamic masking) refused, project has no organization
- [~] Static masking: `email_masked`, `phone_last4`, `birth_year` built in Dataform
- [~] Test SA `c360-analyst-test`: `c360_gold` READER + Job User, no tag access
- [~] View `c360_gold.dim_customer_360_analyst` (masked fields only)
- [~] Protection proof: `./run_phase2.sh masking` (results: pending)
- [~] Identity benchmark: `docs/identity_resolution_benchmark.md` (results: pending)

## Phase 3: AI foundation [ ]
Model and region availability check (step 0), billing budget alert, Vertex AI connection,
remote embedding and Gemini models, template-generated text corpus with planted facts, embeddings.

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
./run_phase1.sh transform   # Dataform: silver + gold + assertions
./run_phase2.sh verify
```
