# System Architecture

Living document. Solid boxes are built; dashed boxes are planned phases.

```mermaid
flowchart LR
  GEN[src/generate_retail_data.py] -->|Parquet| GCS[(GCS landing<br/>dt=2026-12-07)]
  GCS -->|bq load + metadata| BR[c360_bronze<br/>30-day TTL]
  BR -->|Dataform| SI[c360_silver<br/>customer_identity_map]
  SI -->|Dataform| GO[c360_gold<br/>dim_customer_360 / fct_orders]
  BR --> GO
  GO --> AV[dim_customer_360_analyst<br/>masked view]
  TAX[[Policy tags + data policies<br/>c360_pii_taxonomy]] -.governs.-> SI
  TAX -.governs.-> GO
  DFA[c360_assertions] -.checks.-> SI
  DFA -.checks.-> GO
  TRUTH[(local ground truth)] --> BENCH[identity benchmark]
  SI --> BENCH

  CORP[corpus generator<br/>templates + planted facts] -->|Parquet via GCS| CS[c360_silver<br/>product_catalog_rich<br/>customer_interactions]
  GO --> CORP
  CS -->|Dataform tag ai<br/>PII gate| AI[c360_ai<br/>product_embeddings<br/>interaction_embeddings]
  CONN[[us-west1.vertex-ai-conn<br/>remote models]] -.calls Vertex AI.-> AI
  AI -.-> P4[Phase 4: VECTOR_SEARCH +<br/>grounded answers]
  GO -.-> P5[Phase 5: BigQuery ML<br/>churn, CLV, segments, return risk]
  P5 -.-> P6[Phase 6: object tables,<br/>multimodal attributes]
  P4 -.-> P7[Phase 7: retention agent<br/>+ evaluation]
  P5 -.-> P7
  P6 -.-> P7
  P7 -.-> P8[Phase 8: UI + operations]

  classDef planned stroke-dasharray: 5 5
  class P4,P5,P6,P7,P8 planned
```

## Inventory

| Object | Type | Built by | Notes |
|---|---|---|---|
| `gs://retail-c360-lab-retail-c360-raw` | GCS bucket | run_phase1 setup | us-west1, uniform access, public access prevention |
| `c360_bronze.crm_customers`, `products`, `orders`, `order_items` | Tables | run_phase1 bronze | Raw + `_ingested_at`, `_source_file`; 30-day TTL |
| `c360_silver.customer_identity_map` | Table | Dataform | Clustered by `master_customer_id`; email/phone tagged |
| `c360_gold.fct_orders` | Table | Dataform | Partitioned by `order_date`, clustered by `master_customer_id` |
| `c360_gold.dim_customer_360` | Table | Dataform | Clustered by `master_customer_id`; 6 PII columns tagged; masked copies untagged |
| `c360_gold.dim_customer_360_analyst` | View | Dataform | Analyst access path; masked fields only |
| `c360_assertions.*` | Views | Dataform | One per assertion; empty result = pass |
| `c360_pii_taxonomy` | Policy tag taxonomy | setup_governance.py | Fine-grained access control on |
| Data policies (dynamic masking) | Not created | setup_governance.py | Requires a Google Cloud organization; static masking used |
| `c360-analyst-test` | Service account | run_phase2 setup | Masking proof identity |
| `c360_silver.product_catalog_rich`, `customer_interactions` | Tables | run_phase3 corpus | Template corpus, no contact PII |
| `us-west1.vertex-ai-conn` | BigQuery connection | run_phase3 setup | Service account holds Vertex AI User |
| `c360_ai.text_model`, `c360_ai.embedding_model` | Remote models | src/select_models.py | Endpoints in `config/models.env` |
| `c360_ai.product_embeddings`, `interaction_embeddings` | Incremental tables | Dataform (tag ai) | 768-dim, gated on PII assertion |
| Budget "retail-c360-lab monthly" | Billing budget | run_phase3 budget | $20, alerts 50/90/100% |

## Access model

| Identity | Bronze | Silver | Gold PII columns |
|---|---|---|---|
| Engineer (project owner + Fine-Grained Reader) | Read | Read | Raw values |
| Analyst SA (Job User, gold READER) | No access | No access | Denied; reads masked copies in analyst view |
| Anyone else | No access | No access | No access |
