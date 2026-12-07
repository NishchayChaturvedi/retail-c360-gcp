# Retail Customer 360 on GCP: Phase 1 (structured foundation)

GCS landing -> BigQuery bronze -> silver identity spine -> gold marts, in `us-west1`.

```
src/generate_retail_data.py        messy omnichannel data -> Parquet -> gs://<project>-retail-c360-raw/landing/dt=2026-12-07/
sql/01_silver_identity_map.sql     c360_silver.customer_identity_map (loyalty_id > email > phone)
sql/03_gold_fct_orders.sql         c360_gold.fct_orders (line grain, signed returns; partitioned + clustered)
sql/02_gold_dim_customer_360.sql   c360_gold.dim_customer_360 (reads fct_orders, so runs after 03)
sql/04_verify_row_counts.sql       row counts by layer
sql/05_verify_quality.sql          identity distribution, dedupe, revenue reconciliation
docs/phase1_snowflake_to_gcp.md    Snowflake -> BigQuery translation notes
run_phase1.sh                      end-to-end runner
```

Run (Cloud Shell or any machine with gcloud, bq, python3):

```bash
gcloud config set project <your-project>
./run_phase1.sh            # or one step: setup | generate | bronze | transform | verify
```

Out of scope for Phase 1: embeddings, vector search, multimodal enrichment, agents, evaluation pipelines.
A ground-truth CRM-record-to-person file is written locally to `data/_truth/` for later identity evaluation.
