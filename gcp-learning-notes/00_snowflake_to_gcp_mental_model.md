# 00: Snowflake to GCP Mental Model (Phase 1)

Scope: the structured Customer 360 foundation (GCS landing, BigQuery bronze, silver identity spine, gold marts) in `us-west1`.

## 1. Compute: virtual warehouses vs slots

| Concern | Snowflake | BigQuery |
|---|---|---|
| Unit of compute | Virtual warehouse (XS to 6XL), credits per second while running | Slots (virtual CPUs) allocated per query by the service |
| Default billing | Warehouse uptime, regardless of bytes read | On-demand: bytes processed per query ($6.25/TiB, first 1 TiB per month free, 10 MB minimum per table referenced) |
| Predictable spend | Fixed warehouse size, auto-suspend, resource monitors | Editions with slot reservations and autoscaler (billed per slot-hour), or on-demand with byte caps |
| Concurrency | Multi-cluster warehouses | Shared pool (around 2,000 concurrent slots per project on-demand) or reserved slots |
| Cost guardrail in this repo | Resource monitor + auto-suspend | `--maximum_bytes_billed` on every query (1 GB cap, set in `scripts/common.sh`) and a 30-day default table expiration on bronze |

Mental shift: on Snowflake you pay for how long compute runs; on BigQuery on-demand you pay for how much data a query reads. Query design (column selection, partition filters) becomes the primary cost lever. `SELECT *` is a cost decision on BigQuery.

## 2. Ingestion: stages and Snowpipe vs GCS landing and `bq load`

| Concern | Snowflake | This project on GCP |
|---|---|---|
| Landing zone | Internal or external stage (`@stage/path`) | GCS bucket, Hive-style prefix `landing/dt=2026-12-07/` |
| Batch load | `COPY INTO` (uses a running warehouse) | `bq load --source_format=PARQUET` (batch loads run on a free shared slot pool) |
| Continuous load | Snowpipe (auto-ingest via cloud events) | No single equivalent. Options: GCS event to Eventarc/Cloud Run issuing load jobs, BigQuery Data Transfer Service from GCS, or the Storage Write API for streaming |
| File lineage | `METADATA$FILENAME` in `COPY` | Here: staging load, then CTAS adding `_source_file` and `_ingested_at`. Alternative: external table over GCS, which exposes the `_FILE_NAME` pseudo-column per row |
| Schema | Inferred via `INFER_SCHEMA` or declared | Self-describing from Parquet; types set explicitly in the generator's PyArrow schemas |

Bronze pattern used: `bq load` into `_stg_<table>` (replace), `CREATE OR REPLACE TABLE c360_bronze.<table> AS SELECT *, CURRENT_TIMESTAMP() AS _ingested_at, '<gcs uri>' AS _source_file`, drop staging. Idempotent on rerun.

## 3. Physical design: micro-partitions and clustering vs partitioning and clustering

| Concern | Snowflake | BigQuery |
|---|---|---|
| Base layout | Automatic micro-partitions with min/max metadata; pruning works on any column | No automatic pruning by column unless the table is partitioned or clustered |
| Partitioning | Not user-declared | Declared: `PARTITION BY order_date` (DATE, TIMESTAMP truncation, integer range, or ingestion time). Pruning requires a filter directly on the partition column |
| Clustering | Optional cluster keys; Automatic Clustering consumes credits | `CLUSTER BY` up to 4 columns; automatic re-clustering at no charge |
| Guardrail | n/a | `require_partition_filter = TRUE` makes unfiltered scans fail (left off here so row-count verification stays simple) |
| Cost estimate before running | Query profile after the fact | `bq query --dry_run` returns bytes that would be processed |

Applied here:
- `c360_gold.fct_orders`: `PARTITION BY order_date CLUSTER BY master_customer_id`. Date-bounded analytics prune partitions; single-customer lookups prune blocks within them.
- `c360_gold.dim_customer_360` and `c360_silver.customer_identity_map`: `CLUSTER BY master_customer_id` (no natural date filter on a dimension).

## 4. Sample partition-pruned queries

Check bytes before running (swap `--dry_run` off to execute):

```bash
bq --location=us-west1 query --use_legacy_sql=false --dry_run '<query>'
```

Prunes to 30 daily partitions:

```sql
SELECT channel, SUM(net_revenue) AS net_revenue, SUM(gross_margin) AS gross_margin
FROM c360_gold.fct_orders
WHERE order_date BETWEEN '2026-11-01' AND '2026-11-30'
GROUP BY channel;
```

Partition pruning plus cluster pruning (one customer, one quarter):

```sql
SELECT order_date, order_id, order_type, channel, sku_id, net_units, net_revenue
FROM c360_gold.fct_orders
WHERE order_date >= '2026-09-01'
  AND master_customer_id = 'MC_xxxxxxxxxxxxxxxx'   -- pick one from dim_customer_360
ORDER BY order_ts;
```

Black Friday week returns by department (return lines land on the return date):

```sql
SELECT department, SUM(return_amount) AS returns, COUNT(DISTINCT order_id) AS return_orders
FROM c360_gold.fct_orders
WHERE order_date BETWEEN '2026-11-27' AND '2026-12-07'
  AND order_type = 'ORDER_RETURN'
GROUP BY department
ORDER BY returns DESC;
```

Anti-pattern (wrapping the partition column defeats pruning):

```sql
-- scans every partition
SELECT SUM(net_revenue) FROM c360_gold.fct_orders
WHERE FORMAT_DATE('%Y-%m', order_date) = '2026-11';
```

Note: at Phase 1 volumes (tens of MB) the 10 MB per-table minimum hides most of the dollar effect. Compare `bytes processed` across the dry runs to see the pruning itself.

## 5. Identity spine design choices (portable across both platforms)

- Deterministic waterfall: loyalty_id, then normalized email, then normalized 10-digit phone, then guest-to-guest links. One hop only.
- Junk placeholders (`noemail@noemail.com`, `0000000000`, `5555555555`) are nulled before matching.
- A key that maps to more than one anchor (household phone) blocks the merge and sets `is_ambiguous` for stewardship.
- `master_customer_id` is a hash of the anchor key. Reruns are stable; a persistent ID registry is the production step for IDs that must survive anchor changes (guest joins loyalty).
- Revenue logic lives once in `fct_orders`; `dim_customer_360` aggregates from it, and `sql/05_verify_quality.sql` reconciles the two to zero.
