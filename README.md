# Retail Customer 360 on GCP

A phased retail Customer 360 on Google Cloud: GCS landing, BigQuery bronze/silver/gold,
Dataform, column-level PII governance, and (planned) Vertex AI retrieval, multimodal
enrichment and an evaluated agent. Each phase includes Snowflake-to-GCP translation notes.

Project `retail-c360-lab` | Region `us-west1` | Status: see [ROADMAP.md](ROADMAP.md)

```
src/generate_retail_data.py              synthetic messy omnichannel data -> Parquet -> GCS
src/setup_governance.py                  PII taxonomy, policy tags, masking rules, access
src/verify_masking.py                    raw vs masked proof with a test service account
src/evaluate_identity_resolution.py      precision / recall vs ground truth
src/select_models.py                     smoke-tests Gemini endpoints, creates remote models
src/generate_unstructured_corpus.py      template corpus with planted facts
dataform/                                silver + gold transforms and assertions (source of truth)
sql/04-07_verify_*.sql                   row counts, quality, governance, AI checks
run_phase1-3.sh                          idempotent runners (setup | ... | verify)
docs/architecture/                       living architecture diagram and inventory
docs/adr/                                architecture decision records
gcp-learning-notes/                      business walkthrough, GCP ramp guide, per-phase notes
AGENTS.md                                rules for coding agents (CLAUDE.md, GEMINI.md point here)
```

## Phase 1 results

From `./run_phase1.sh verify` on 2026-12-07.

**Row counts**

| Layer | Table | Rows |
|---|---|---|
| bronze | crm_customers | 10,000 |
| bronze | products | 1,000 |
| bronze | orders | 40,000 |
| bronze | order_items | 100,000 |
| silver | customer_identity_map | 10,000 |
| gold | dim_customer_360 | 8,308 |
| gold | fct_orders | 99,600 |

`fct_orders` is 400 rows below bronze because duplicate CDC resends of the same order line
are removed.

**Identity resolution**

10,000 CRM records resolved to 8,308 master customers (the generator created 8,300 real
persons). 1,590 customers are stitched from 2+ profiles; the largest cluster has 4 records;
8 records were held back as ambiguous (shared household phones).

| match_rule | Records |
|---|---|
| LOYALTY_ID | 5,977 |
| GUEST_EMAIL | 2,690 |
| EMAIL | 450 |
| GUEST_PHONE | 318 |
| PHONE | 292 |
| UNMATCHED | 189 |
| GUEST_PHONE_TO_EMAIL | 84 |

**Data quality**

| Check | Result |
|---|---|
| Duplicate order lines in gold | 0 |
| Unknown channel labels after standardization | 0 |
| Order lines without a product | 0 |
| fct identified net revenue minus dim net spend | 0 |
| Order lines from anonymous POS sales | 3,278 |

**Business metrics**

| Metric | Value |
|---|---|
| Sales (after discounts) | 6,537,537.47 |
| Returns | 238,651.25 |
| Net revenue | 6,298,886.22 |
| Gross margin | 46.19% |
| Return orders share of orders | 8.0% |

Channel preference: POS_STORE 3,221 | ECOMMERCE 2,262 | OMNICHANNEL 1,400 | NO_PURCHASES 1,425

## Phase 2 results

From `./run_phase2.sh masking | benchmark | verify` on 2026-12-07.

| Check | Result |
|---|---|
| Dataform assertions (uniqueness, non-null, row rules, reconciliation, coverage) | All pass |
| PII columns protected by policy tags | 8 |
| Engineer (Fine-Grained Reader) reads raw PII | Pass |
| Analyst reads masked view, values consistent with raw | Pass |
| Analyst denied raw PII column (column-level security) | Pass (403) |
| Analyst denied bronze (dataset IAM) | Pass (403) |
| Identity resolution precision / recall / F1 | 1.0000 / 0.9950 / 0.9975 |
| False merges / false splits | 0.0000% / 0.5009% |

Dynamic data masking needs a Google Cloud organization; this personal project has none, so
analysts read masked columns built in Dataform. Details: `docs/adr/002-*.md`.

## Phase 3 results

From `./run_phase3.sh verify` on 2026-12-07.

| Item | Result |
|---|---|
| Text model | `gemini-3.8-flash` (global endpoint) |
| Embedding model | `gemini-embedding-001` (us-west1, 768 dims) |
| Corpus | 1,000 products, 5,000 interactions, 0 rows with contact PII |
| Planted facts for evaluation | 35 |
| Embeddings | 1,000 products, 5,000 interactions |
| Nearest-neighbour sanity (same category in top 5) | 0.668 vs 0.0504 by chance |

## Run

```bash
export GOOGLE_CLOUD_PROJECT=retail-c360-lab
./run_phase1.sh            # setup | generate | bronze | transform | verify
./run_phase2.sh            # setup | governance | transform | masking | benchmark | verify
./run_phase3.sh            # setup | budget | models | corpus | embed | verify
```

Bronze tables expire 30 days after load; silver and gold do not. Rebuild bronze with
`./run_phase1.sh bronze`, then `./run_phase1.sh transform`.
