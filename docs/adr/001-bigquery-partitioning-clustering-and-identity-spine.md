# ADR 001: BigQuery partitioning, clustering and the identity spine

Status: Accepted (Phase 1) | Date: 2026-12-07

## Context
Omnichannel CRM data holds duplicate profiles (POS, ecommerce, loyalty app, guest checkouts)
with inconsistent emails and phones. Analytics needs one customer key and a sales fact that
is cheap to filter by date and by customer under on-demand (bytes-scanned) pricing.

## Decisions
1. **Deterministic waterfall identity resolution** in silver: loyalty_id > normalized email >
   normalized phone > guest-to-guest links, one hop only.
   - Junk placeholders (`noemail@noemail.com`, `0000000000`) are nulled before matching.
   - A key mapping to 2+ anchors (household phone) blocks the merge and sets `is_ambiguous`.
   - `master_customer_id` = hash of the anchor key; stable across reruns.
2. **`fct_orders` at order-line grain, signed for returns**, partitioned by `order_date`
   (business date, America/Los_Angeles) and clustered by `master_customer_id`.
3. **`dim_customer_360` clustered by `master_customer_id`**, field-level survivorship
   (loyalty records first, then freshest), metrics aggregated from `fct_orders` only.

## Alternatives considered
- Transitive connected components (label propagation): higher recall, but one shared phone
  can chain unrelated households together. Rejected for precision.
- Probabilistic matching (name and address similarity): deferred; needs the benchmark in
  `docs/identity_resolution_benchmark.md` to prove it beats the waterfall.

## Consequences
- Precision protected by design; some true duplicates stay split. Measured 2026-12-07:
  precision 1.0000, recall 0.9950, false-merge 0.0000%, false-split 0.5009%.
- A guest who later joins loyalty gets a new master ID. Production needs a persistent ID
  registry that carries IDs forward.
- Date-filtered fact queries prune partitions; per-customer lookups prune clustered blocks.

## Snowflake comparison
| Concern | Snowflake | BigQuery (this repo) |
|---|---|---|
| Pruning | Automatic micro-partitions on any column | Declared partition column + up to 4 cluster columns |
| Clustering upkeep | Automatic Clustering, billed in credits | Automatic re-clustering, no charge |
| Cost of a bad filter | Longer warehouse runtime | More bytes billed per query |
| Identity logic | Same SQL pattern | Same SQL pattern; `QUALIFY`, `SHA256`, `TO_HEX` all native |
