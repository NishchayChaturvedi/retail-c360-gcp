# ADR 002: Dataform and column governance (vs Snowflake masking policies)

Status: Accepted (Phase 2) | Date: 2026-12-07

## Context
Phase 1 ran transforms as hand-ordered SQL files from a shell script, with no tests and no
PII controls. The gold customer table exposes email, phone, name, address and birth date.

## Decisions
1. **Dataform is the source of truth for silver and gold.** `ref()` builds the dependency
   graph (no manual 01 > 03 > 02 ordering). Assertions run with every build:
   `uniqueKey`, `nonNull`, `rowConditions`, plus custom assertions for fct-to-dim
   reconciliation and identity coverage. Run with the Dataform CLI from Cloud Shell; no
   managed Dataform repository yet (avoids a GitHub token in Secret Manager).
2. **Column-level security with policy tags, plus static masked columns.**

   | Column(s) | Policy tag | Analyst path (untagged column) |
   |---|---|---|
   | `email`, silver `email_norm` | PII_EMAIL | `email_masked` (`XXXXX@domain`) |
   | `phone`, silver `phone_norm` | PII_PHONE | `phone_last4` |
   | `first_name`, `last_name`, `address_line1` | PII_NAME_ADDRESS | not exposed |
   | `birth_date` | PII_DOB | `birth_year` |

   All four tags sit under HIGH_PII. Fine-Grained Reader on HIGH_PII = raw values; anyone
   else is denied the tagged columns and uses the masked copies via
   `dim_customer_360_analyst`.
3. **Finding: dynamic data masking needs a Google Cloud organization.** Creating a data
   policy in this personal (no-org) project returned: "needs to belong to an organization
   to manage DataPolicies." Masking is therefore computed in Dataform (static) instead of at
   query time (dynamic). `src/setup_governance.py` still attempts data policies, so moving
   the project into an organization and rerunning `./run_phase2.sh governance` enables
   dynamic masking with no code change. Tags are applied by Dataform (`bigqueryPolicyTags`,
   IDs passed as compile vars), so every rebuild re-applies them.
4. **Raw layers are locked by dataset IAM.** Analysts get READER on `c360_gold` only.
   Bronze is untagged and reachable only by engineers.
5. **PII minimization in silver:** the anchor key (which can contain an email or phone) is no
   longer published; only its type is.
6. **Expiration:** bronze keeps a 30-day TTL (rebuildable from GCS); silver, gold and
   assertions have none.

## Consequences
- Protection is proven with a separate service account, because a project owner holding
  Fine-Grained Reader always sees raw values.
- Static masking trade-off: masked copies are stored, so changing a masking rule needs a
  rebuild, and every new PII column needs its own masked twin. Dynamic masking avoids both.
- Dataform CLI jobs cannot set `maximum_bytes_billed`; tables are far below 1 GB. At scale,
  add a project-level query quota.
- Data lineage API left off: it bills Dataplex premium processing per project with no
  BigQuery-only switch. The Dataform graph documents lineage in the repo.

## Snowflake comparison
| Concern | Snowflake | BigQuery (this repo) |
|---|---|---|
| Transform framework | dbt (most common) | Dataform (native, SQLX/JS, free) |
| Tests | dbt tests | Dataform assertions (materialized as views) |
| Masking definition | `CREATE MASKING POLICY` SQL function using `CURRENT_ROLE()` | Data policy on a policy tag (needs an organization); here: masked columns built in Dataform |
| Attaching masking | `ALTER TABLE ... SET MASKING POLICY` or tag-based masking | Policy tag on the column |
| Who sees raw | Role logic inside the policy function | IAM: Fine-Grained Reader; others denied the column |
| Row filtering | Row access policies | Row-level access policies (not used yet) |
