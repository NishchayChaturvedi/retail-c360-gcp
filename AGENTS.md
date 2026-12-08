# Agent Instructions: retail-c360-gcp

Applies to any coding agent (Claude, Gemini, others) working in this repo.

## Read first
1. `ROADMAP.md`: phase status, resource IDs, verified numbers, next step.
2. `docs/architecture/system_architecture.md`: current architecture and table inventory.

## Environment
- GCP project `retail-c360-lab`, region `us-west1`. Never run against `cloudshell-*` projects
  (Gemini CLI injects `cloudshell-gca` into `GOOGLE_CLOUD_PROJECT`; `scripts/common.sh` refuses it).
- Runners: `./run_phase1.sh`, `./run_phase2.sh`, `./run_phase3.sh` (each step idempotent).
- Dataform tags: `core` (silver/gold, no model calls) and `ai` (embeddings, bills Vertex AI).

## Rules
- **Cost guardrail:** every BigQuery query issued by repo scripts sets
  `maximum_bytes_billed=1000000000` (1 GB). Exception: Dataform CLI jobs, which cannot set it;
  they read tables well under 1 GB. Keep it that way or add a project query quota.
- **Model spend:** remote model calls bill on Vertex AI, outside the bytes cap. Never run
  tag `ai` or model-calling SQL in loops; the $20 budget alert is the backstop.
- **Approval checkpoints:** list new APIs, IAM bindings and resources before creating them.
  Stop after each phase's verify step for human review.
- **Source of truth for transforms:** `dataform/`. `sql/` holds verification queries only.
- **PII:** never print raw PII in docs or commits. Tagged columns are listed in
  `docs/adr/002-dataform-and-column-governance-vs-snowflake-masking.md`.
- **No secrets in git:** no keys, tokens, `.df-credentials.json`, or `config/*.env`.
- **Numbers:** only figures produced by a verify/benchmark run go in docs. Otherwise mark DRAFT.
- **Docs every phase:** update `ROADMAP.md`, the architecture doc, the phase ADR, and the
  phase note in `gcp-learning-notes/` (always include the Snowflake comparison).
- **Running learning docs (update after every phase, never replace):**
  - `gcp-learning-notes/business_walkthrough.md`: plain-language story for business
    readers, one running example (Maria), verified figures, illustrative ones labeled.
  - `gcp-learning-notes/gcp_ramp_guide.md`: add a concept card per new GCP concept
    (definition, how it appears here, Snowflake equivalent, interview Q&A), plus new
    gotchas, cheat-sheet commands, and interview questions. Update "Last updated".
- **Style:** no em dashes in docs.
