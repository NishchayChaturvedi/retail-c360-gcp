# 01: Governance, Dataform and Lineage

## One running example

A customer row in `c360_gold.dim_customer_360` (values illustrative):

| master_customer_id | email | phone | last_name | birth_date |
|---|---|---|---|---|
| MC_1a2b... | maria.lopez42@gmail.com | 4085551234 | Lopez | 1988-06-14 |

Dataform also writes untagged masked copies on the same row:
`email_masked = XXXXX@gmail.com`, `phone_last4 = 1234`, `birth_year = 1988`.

| Who | IAM they hold | `SELECT email FROM dim_customer_360` | `SELECT email_masked FROM dim_customer_360_analyst` |
|---|---|---|---|
| Engineer | Fine-Grained Reader on HIGH_PII | maria.lopez42@gmail.com | XXXXX@gmail.com |
| Analyst (test SA) | c360_gold READER only | Access denied (column-level security) | XXXXX@gmail.com |
| Anyone else | none | Access denied | Access denied |

The policy tag on `email` decides who may read the raw column. The analyst path never
touches a tagged column, so it works without tag access.

## How the pieces connect

1. **Taxonomy** `c360_pii_taxonomy` holds **policy tags** (HIGH_PII > PII_EMAIL, PII_PHONE,
   PII_NAME_ADDRESS, PII_DOB). A tag is a classification label with IAM attached.
2. **Column** gets the tag. Dataform sets it on every build via `bigqueryPolicyTags`.
3. **IAM** on the tag decides who can select the column (Fine-Grained Reader).
4. **Dynamic masking** (data policy = tag + rule such as EMAIL_MASK, granted via Masked
   Reader) would let the same column return masked values instead of an error. BigQuery
   requires the project to sit in a Google Cloud organization for this; this lab project
   has none, so masking is precomputed in Dataform.

## Snowflake translation

| Snowflake | BigQuery |
|---|---|
| `CREATE MASKING POLICY email_mask AS (v STRING) RETURNS STRING -> CASE WHEN CURRENT_ROLE() IN ('PII_ADMIN') THEN v ELSE '***' END` | Data policy with rule EMAIL_MASK (org required); here a masked column built in Dataform |
| Role `PII_ADMIN` sees raw | Fine-Grained Reader on the policy tag |
| Role `ANALYST` sees masked | Masked Reader on the data policy (org), or denied + masked column (no org) |
| Tag-based masking (`ALTER TAG ... SET MASKING POLICY`) | Policy tags are always the attachment point |
| dbt model + tests | Dataform `publish()` / SQLX + assertions |
| `ACCESS_HISTORY` / Horizon lineage | Data Lineage API (billed, off here) + Dataform graph |

Key mental shift: in Snowflake the masking logic is SQL that checks the role at query time.
In BigQuery the logic is a fixed rule, and *who* gets which rule is pure IAM. And BigQuery
gates dynamic masking on having an organization; Snowflake masking works in any account
with Enterprise edition.

## Dataform in one paragraph
Each table is a `publish()` (JS) or `config {}` (SQLX) definition. `ref("x")` both resolves
the table name and adds a dependency edge, so `dataform run` builds silver, then fct, then dim,
then assertions, in the right order. An assertion is a query that must return zero rows;
Dataform saves it as a view in `c360_assertions` so a failure can be inspected later.

## Interview talking points
- Why tags in the transform code: `CREATE OR REPLACE` recreates the table; tags applied by
  hand afterwards would silently disappear on the next build.
- Why masking became static here: data policies require an organization. Knowing that
  constraint, and the fallback pattern, is itself a useful answer.
- Why a test service account: owners holding Fine-Grained Reader always see raw data, so
  testing masking as yourself proves nothing.
- Why bronze is untagged: raw zones are protected by dataset IAM; tagging every landing
  column adds maintenance with little gain when only engineers can read the dataset.
