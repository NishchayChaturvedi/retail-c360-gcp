# 02: Embeddings, Vector Search and Grounded Answers

Phase 3 covers embeddings; Phase 4 adds search and grounded answers to this note.

## One running example

Three interactions about the same planted product, **Solace Shoes 427 (SKU-100991)**
(illustrative; real IDs come from `data/_truth/corpus_facts.jsonl` after your run):

| interaction | text |
|---|---|
| INT-A (return) | "Return of Solace Shoes 427. It runs a full size small..." |
| INT-B (review) | "Review of Solace Shoes 427, 2/5. Sizing runs small. Size up..." |
| INT-C (chat) | "Customer asked about sizing for Solace Shoes 427. Agent noted it runs small..." |

A question like **"which shoes do customers say are too tight?"** shares almost no words
with INT-A ("tight" vs "small"). Keyword search misses it. An embedding turns each text
into 768 numbers that encode meaning, so "too tight" and "runs small" land close together.

## How the pieces connect

1. **Connection** `us-west1.vertex-ai-conn`: a BigQuery object with its own Google service
   account. That account gets Vertex AI User, so BigQuery can call models on your behalf.
2. **Remote model** `c360_ai.embedding_model`: a BigQuery pointer to a Vertex AI endpoint
   (for example `gemini-embedding-2`). No model weights live in BigQuery.
3. **`AI.GENERATE_EMBEDDING`**: sends each row's `content` column to the model and returns
   `embedding` (ARRAY<FLOAT64>) and `status` (empty = success). Other columns pass through,
   so metadata (department, interaction type) stays attached for filtering later.
4. **Dataform incremental table**: next run only embeds rows not already stored, and
   retries rows that failed.

## Task types
Documents are embedded with `RETRIEVAL_DOCUMENT`. In Phase 4, questions are embedded with
`RETRIEVAL_QUERY`: the model optimizes the pair so a short question lands near the long
document that answers it.

## Snowflake translation

| Snowflake | BigQuery |
|---|---|
| `SNOWFLAKE.CORTEX.EMBED_TEXT_768('model', text)` | `AI.GENERATE_EMBEDDING(MODEL c360_ai.embedding_model, (SELECT text AS content ...))` |
| `VECTOR(FLOAT, 768)` column | `ARRAY<FLOAT64>` column (length 768) |
| `VECTOR_COSINE_SIMILARITY(a, b)` | `ML.DISTANCE(a, b, 'COSINE')` (distance = 1 - similarity) |
| Cortex Search service | `VECTOR_SEARCH` (+ optional vector index), Phase 4 |
| Cortex models need no setup | Connection + service account + IAM grant first |

## Regional vs global endpoints
Data lives in `us-west1`, but the newest Gemini models are only served on Google's global
endpoint. BigQuery lets a regional dataset call a global endpoint (full URL in `ENDPOINT`),
with one catch: storage stays regional, inference may not. Snowflake Cortex has the same
question under a different name (cross-region inference, off by default).

## Interview talking points
- Why the first error was misleading: BigQuery said "eligible paid billing account in a
  supported region" when the real cause was a model not served in that region. A direct
  REST call to the regional and global endpoints isolated it in one step.
- Why a smoke test picks the model: Gemini versions retire on a published schedule
  (`gemini-2.5-flash` retired 2026-10-20). Hardcoding model names is a production risk.
- Why 768 dimensions: storage and distance cost scale with dimensions; for short
  retail text the quality loss is small. State it as a tunable, measured in Phase 6.
- Why a PII assertion gates embeddings: once text is embedded and sent to a model, you
  cannot un-send it. Check before the call.
- Why bytes caps are not enough: model calls bill per token on Vertex AI, outside the
  BigQuery bytes meter. Budget alerts cover that gap.
