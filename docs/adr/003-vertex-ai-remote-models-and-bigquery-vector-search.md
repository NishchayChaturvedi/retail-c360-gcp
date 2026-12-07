# ADR 003: Vertex AI remote models and embeddings in BigQuery

Status: Accepted (Phase 3), vector search section completed in Phase 4 | Date: 2026-12-07

## Context
Phase 3 adds text understanding: product descriptions and customer interactions need
embeddings for semantic search (Phase 4), and a Gemini text model is needed for grounded
answers. Data already lives in BigQuery `us-west1`.

## Decisions
1. **Call models from SQL through BigQuery remote models** over a Cloud resource connection
   (`us-west1.vertex-ai-conn`), rather than exporting data to a Python service. Data stays in
   BigQuery, IAM stays in one place, and Dataform can orchestrate embedding builds.
2. **Choose endpoints by smoke test, not from memory.** `src/select_models.py` tries
   candidates in order and keeps the first that answers from `us-west1`:
   text `gemini-3.8-flash` > `gemini-3.5-flash` > `gemini-3.5-flash-lite`;
   embeddings `gemini-embedding-2` > `gemini-embedding-001`. The original plan's
   `gemini-2.5-flash` was retired on 2026-10-20. Chosen endpoints go to `config/models.env`
   and are recorded in `ROADMAP.md`.
3. **Separate `c360_ai` dataset** for models and embeddings: AI access can be granted or
   revoked without touching business tables, and AI storage is easy to track.
4. **768-dimension embeddings** (`output_dimensionality`), down from the 3,072 default:
   a quarter of the storage and distance-computation cost; ample for 6,000 short documents.
5. **Incremental embedding tables in Dataform** (tag `ai`): only new rows are sent to the
   model; rows whose call failed (`status != ''`) are not stored, so the next run retries
   them. Embedding builds are gated on a PII assertion over the source text.
6. **Template-generated corpus with planted facts** (no LLM generation): free, repeatable,
   and gradeable. Facts are chosen from real return data (most DID_NOT_FIT and DAMAGED
   returns), so text and numbers agree.
7. **Cost guardrails:** `maximum_bytes_billed` caps BigQuery scans only; model calls bill on
   Vertex AI. A $20/month budget alert (50/90/100%) on the project covers model spend.

## Consequences
- The connection's service account holds Vertex AI User; anyone who can use a remote model
  in `c360_ai` can trigger model spend. Restrict `c360_ai` write/model use accordingly.
- Changing the embedding model invalidates every stored vector (models are mathematically
  incompatible); the incremental tables must be fully rebuilt (`--full-refresh`).
- Product descriptions are templated per category, so same-category similarity is expected
  to be high; the sanity check in `sql/07_verify_ai.sql` compares against chance level.

## Vector search (Phase 4)
To be completed: brute-force `VECTOR_SEARCH` at this scale vs `CREATE VECTOR INDEX`.

## Snowflake comparison
| Concern | Snowflake | BigQuery (this repo) |
|---|---|---|
| Call an LLM from SQL | Cortex `COMPLETE()` (Snowflake-hosted models) | Remote model over Vertex AI + `ML.GENERATE_TEXT` / `AI.GENERATE_TEXT` |
| Embeddings from SQL | Cortex `EMBED_TEXT_768/1024()` | `AI.GENERATE_EMBEDDING` with `output_dimensionality` |
| Model access setup | None (built into account, role-gated) | Connection + service account + Vertex AI User grant |
| Vector type | `VECTOR(FLOAT, n)` | `ARRAY<FLOAT64>` |
| Model spend | Credits on the Cortex meter | Vertex AI billing, separate from query bytes |
