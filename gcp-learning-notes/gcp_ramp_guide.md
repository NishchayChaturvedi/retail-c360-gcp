# GCP Ramp Guide (for a Snowflake practitioner)

Every GCP concept used in this project: definition, how it shows up here, the Snowflake
equivalent, and interview questions with answers. Updated after every phase.
Phase-specific deep dives live in `00_`, `01_`, `02_` notes in this folder.

Last updated: Phase 3 complete (2026-12-07)

---

## Five mental shifts

| # | Snowflake habit | GCP reality |
|---|---|---|
| 1 | Cost = warehouse running time | On-demand cost = **bytes scanned**. `SELECT *` and missing date filters cost money |
| 2 | Pruning is automatic (micro-partitions) | You **declare** partitioning and clustering |
| 3 | Roles and grants inside the database | **IAM** everywhere; services act through **service accounts** |
| 4 | Features are on by default | **Enable APIs**, create connections, grant roles first |
| 5 | Features follow your edition | Some features follow your **resource hierarchy** (dynamic masking needs an organization) |

---

## Concept cards

### 1. Resource hierarchy: organization > folder > project (Phase 1, 2)
**Definition.** Organization (tied to a verified domain) contains folders, which contain
projects. Projects hold resources and billing; IAM and org policies inherit downward.
**Here.** `retail-c360-lab` is a standalone project with no organization. That blocked
BigQuery data policies (dynamic masking) in Phase 2.
**Snowflake.** Organization > accounts > databases. No folder layer.
**Q:** Why would a company put analytics projects under folders?
**A:** To apply IAM and org policies once (for example, restrict regions or public sharing)
and inherit them, and to separate billing and blast radius per team or environment.

### 2. APIs and service enablement (all phases)
**Definition.** Each GCP service is an API turned on per project (`gcloud services enable`).
**Here.** We enabled BigQuery, Storage, Data Catalog, BigQuery Data Policy, IAM, IAM
Credentials, Vertex AI, BigQuery Connection, Billing Budgets.
**Snowflake.** No equivalent; features are part of the account.
**Q:** A pipeline fails with "API not enabled". What is the fix and the governance angle?
**A:** Enable it in the project. In enterprises, an org policy may restrict which services
can be enabled, so the request goes through a platform team.

### 3. Cloud Storage and landing zones (Phase 1)
**Definition.** Object storage in buckets; regional, dual-region or multi-region.
**Here.** `gs://retail-c360-lab-retail-c360-raw/landing/dt=2026-12-07/` holds Parquet;
uniform bucket-level access and public access prevention are on.
**Snowflake.** External stage over S3/GCS/Azure, or internal stage.
**Q:** Why a `dt=` folder layout?
**A:** Hive-style partitioning: reloads, backfills and external tables can target one date,
and lifecycle rules can expire old partitions.

### 4. BigQuery datasets and locations (Phase 1)
**Definition.** A dataset groups tables, views and models; it has one location and holds
access and default expiration settings.
**Here.** `c360_bronze` (30-day expiration), `c360_silver`, `c360_gold`, `c360_ai`,
`c360_assertions`, all in `us-west1`.
**Snowflake.** Schema (location is account-level).
**Q:** Can you join a `us-west1` table with an `EU` table?
**A:** Not in one query. Queries run in one location; copy or replicate data first.

### 5. Loading: `bq load` vs streaming (Phase 1)
**Definition.** Batch load jobs read files from Cloud Storage; streaming uses the Storage
Write API.
**Here.** `bq load --source_format=PARQUET` into staging, then CTAS adds `_ingested_at`
and `_source_file`.
**Snowflake.** `COPY INTO` (batch), Snowpipe / Snowpipe Streaming (continuous).
**Q:** Snowpipe equivalent on GCP?
**A:** No single service. Common patterns: GCS event to Eventarc or Cloud Run issuing load
jobs, BigQuery Data Transfer Service from GCS, or the Storage Write API for streaming.

### 6. Pricing: on-demand vs editions (Phase 1)
**Definition.** On-demand bills bytes processed (first 1 TiB per month free); editions bill
slot-hours with autoscaling and reservations.
**Here.** On-demand, with `maximum_bytes_billed = 1 GB` on every repo query.
**Snowflake.** Credits per second of warehouse uptime; resource monitors.
**Q:** When switch from on-demand to editions?
**A:** When spend is steady and high enough that reserved slots are cheaper, or when you
need predictable cost, workload isolation, or features tied to editions.

### 7. Partitioning and clustering (Phase 1)
**Definition.** Partitioning splits a table by date, timestamp or integer range; queries
filtering on it skip partitions. Clustering sorts data within partitions by up to four
columns.
**Here.** `fct_orders` partitioned by `order_date`, clustered by `master_customer_id`.
**Snowflake.** Automatic micro-partitions; optional clustering keys with billed
Automatic Clustering.
**Q:** Why can `WHERE FORMAT_DATE('%Y-%m', order_date) = '2026-11'` scan everything?
**A:** Wrapping the partition column in a function prevents pruning. Filter on the column
directly: `order_date BETWEEN '2026-11-01' AND '2026-11-30'`.

### 8. Identity resolution (Phase 1, 2)
**Definition.** Linking records of the same real entity across sources.
**Here.** Deterministic waterfall: loyalty ID > normalized email > normalized phone >
guest links; junk values nulled; ambiguous keys not merged. Precision 1.0000, recall
0.9950 (verified).
**Snowflake.** Same SQL pattern; no native service. GCP also offers an entity resolution
framework in BigQuery for partner-based matching.
**Q:** Why prefer precision over recall?
**A:** A false merge exposes one customer's data to another and corrupts metrics; a missed
merge only understates value. Measure both against labeled pairs.

### 9. Dataform (Phase 2, 3)
**Definition.** BigQuery-native SQL workflow tool: SQLX/JavaScript definitions, `ref()`
dependency graph, assertions, incremental tables, tags.
**Here.** Owns silver, gold and embedding tables. Tags: `core` (no model calls), `ai`.
**Snowflake.** dbt (most common), or Dynamic Tables for declarative refresh.
**Q:** dbt vs Dataform on GCP?
**A:** Dataform is native, free and integrated with BigQuery IAM and the console; dbt has
a larger ecosystem and is multi-warehouse. Both use `ref()`, tests and incremental logic.

### 10. Assertions (Phase 2, 3)
**Definition.** Queries that must return zero rows; Dataform saves each as a view.
**Here.** Uniqueness, non-null, row rules, fct-to-dim reconciliation, identity coverage,
corpus PII gate before embeddings.
**Snowflake.** dbt tests; Data Metric Functions.
**Q:** How do you stop bad data reaching an expensive step?
**A:** Make the step depend on an assertion. Our embeddings depend on the PII assertion, so
text with emails or phone numbers is never sent to the model.

### 11. IAM roles and service accounts (Phase 2, 3)
**Definition.** IAM binds members (users, groups, service accounts) to roles on resources.
Service accounts are non-human identities.
**Here.** `c360-analyst-test` (Job User, `c360_gold` READER); the BigQuery connection's
service account (Vertex AI User).
**Snowflake.** RBAC roles with grants; service users with key-pair auth.
**Q:** Why grant `roles/bigquery.jobUser` separately from data access?
**A:** Running queries (jobs, billed to a project) and reading data are separate
permissions. Users can query data in one project while billing jobs to another.

### 12. Impersonation (Phase 2)
**Definition.** Acting as a service account with short-lived tokens, allowed by Service
Account Token Creator.
**Here.** `verify_masking.py` queries as the analyst account to prove access controls.
**Snowflake.** `USE ROLE` to switch roles in a session.
**Q:** Why not download a service account key?
**A:** Keys are long-lived secrets that leak. Impersonation issues short-lived tokens and is
auditable.

### 13. Policy tags and column-level security (Phase 2)
**Definition.** A taxonomy of policy tags (Data Catalog / Dataplex) attached to columns.
Without Fine-Grained Reader on the tag, the column is denied.
**Here.** `c360_pii_taxonomy`: HIGH_PII > PII_EMAIL, PII_PHONE, PII_NAME_ADDRESS, PII_DOB;
8 columns tagged by Dataform on every build.
**Snowflake.** Object tags plus masking policies, or column-level grants.
**Q:** Why apply tags in Dataform instead of by hand?
**A:** `CREATE OR REPLACE` recreates the table; hand-applied tags would silently disappear
on the next build.

### 14. Dynamic data masking (Phase 2)
**Definition.** Data policies on policy tags return masked values (for example email mask,
last four characters, year only) to Masked Readers.
**Here.** Blocked: data policies require the project to be in an organization. Fallback:
untagged masked columns built in Dataform plus column-level denial of raw values.
**Snowflake.** Masking policies (SQL with `CURRENT_ROLE()`), tag-based masking.
**Q:** Static vs dynamic masking trade-offs?
**A:** Static stores masked copies: works anywhere but needs a rebuild to change rules and a
twin column per field. Dynamic masks at query time with one column and IAM-driven rules.

### 15. Data lineage (Phase 2, deferred)
**Definition.** Data Lineage API records table-to-table lineage from BigQuery jobs.
**Here.** Not enabled: it bills Dataplex premium processing per project. Dataform's
dependency graph documents lineage in the repo.
**Snowflake.** `ACCESS_HISTORY`, Horizon lineage.
**Q:** How would you show lineage to an auditor cheaply?
**A:** Transformation graph from Dataform/dbt plus `INFORMATION_SCHEMA.JOBS` for who ran
what; enable managed lineage where the audit value justifies the cost.

### 16. Budgets and cost guardrails (Phase 1, 3)
**Definition.** Billing budgets send alerts at thresholds; quotas cap usage;
`maximum_bytes_billed` fails a query before it scans too much.
**Here.** $20/month budget alert (50/90/100%), 1 GB per-query cap.
**Snowflake.** Resource monitors can notify and suspend warehouses.
**Q:** Does `maximum_bytes_billed` cap Gemini costs from SQL?
**A:** No. It caps BigQuery scan bytes; model calls bill on Vertex AI. Use budgets, quotas
and separate pipelines for model-calling steps.

### 17. BigQuery connections (Phase 3)
**Definition.** A connection resource with its own Google-managed service account, used to
reach external services (Vertex AI, Cloud Storage for object tables, Cloud SQL).
**Here.** `us-west1.vertex-ai-conn`, its service account granted Vertex AI User.
**Snowflake.** Storage integrations and external access integrations.
**Q:** Who is billed and authorized when SQL calls Gemini?
**A:** The connection's service account must hold Vertex AI User; Vertex AI usage bills to
the project that owns the endpoint.

### 18. Remote models (Phase 3)
**Definition.** A BigQuery model object pointing at a Vertex AI endpoint; no weights stored.
**Here.** `c360_ai.text_model` (`gemini-3.8-flash`, global endpoint),
`c360_ai.embedding_model` (`gemini-embedding-001`, `us-west1`).
**Snowflake.** Cortex functions referencing a model name.
**Q:** Why choose models by smoke test?
**A:** Models retire on a published schedule (Gemini 2.5 Flash retired in Oct 2026) and
availability differs by region. A test in the target region avoids hardcoded failures.

### 19. Regional vs global endpoints (Phase 3)
**Definition.** Regional endpoints process in one region; the global endpoint routes to
available capacity anywhere.
**Here.** Gemini 3.8 Flash only answered on global; embeddings stayed in `us-west1`.
BigQuery reported the regional failure as a misleading "eligible paid billing account"
error; a direct REST call to both endpoints isolated it.
**Snowflake.** Cortex cross-region inference setting (off by default).
**Q:** What does using the global endpoint mean for data residency?
**A:** Storage stays regional, but prompt text may be processed elsewhere. Regulated data
needs a region-served model or a dataset in a region that serves it.

### 20. Embeddings and task types (Phase 3)
**Definition.** Vectors representing meaning. `RETRIEVAL_DOCUMENT` for stored text,
`RETRIEVAL_QUERY` for questions; `output_dimensionality` trades quality for cost.
**Here.** 6,000 embeddings at 768 dimensions via `AI.GENERATE_EMBEDDING`, built
incrementally with retry-on-failure.
**Snowflake.** `CORTEX.EMBED_TEXT_768/1024`, `VECTOR` type.
**Q:** What happens if you switch embedding models?
**A:** Vectors from different models are not comparable; rebuild every embedding
(`--full-refresh`) and re-validate search quality.

### 21. Vector distance and search (Phase 3; search in Phase 4)
**Definition.** `ML.DISTANCE(a, b, 'COSINE')` measures similarity; `VECTOR_SEARCH` returns
nearest neighbours, optionally using a vector index.
**Here.** Sanity check: top-5 neighbours share category 0.668 vs 0.0504 by chance.
**Snowflake.** `VECTOR_COSINE_SIMILARITY`, Cortex Search.
**Q:** When is a vector index not worth it?
**A:** On small tables, brute-force search is fast and exact; indexes add build cost and
approximate results. Phase 4 documents the threshold.

---

## Commands cheat sheet

| Task | Command |
|---|---|
| Active project | `gcloud config get-value project` |
| Enable an API | `gcloud services enable bigquery.googleapis.com` |
| List datasets / tables | `bq ls` / `bq ls c360_gold` |
| Table schema and options | `bq show --format=prettyjson c360_gold.fct_orders` |
| Estimate bytes before running | `bq query --dry_run --use_legacy_sql=false 'SELECT ...'` |
| Cap a query | `bq query --maximum_bytes_billed=1000000000 ...` |
| Recent jobs and bytes | `SELECT job_id, total_bytes_processed FROM \`region-us-west1\`.INFORMATION_SCHEMA.JOBS ORDER BY creation_time DESC LIMIT 20` |
| Who has access | `gcloud projects get-iam-policy retail-c360-lab` |
| Billing link | `gcloud billing projects describe retail-c360-lab` |
| Dataform run by tag | `npx @dataform/cli run dataform --tags=core` |

## Console map (where to click)

| Need | Console path |
|---|---|
| Tables, schemas, partition/cluster settings | BigQuery > Explorer > table > Details |
| Query cost history | BigQuery > Job history (or INFORMATION_SCHEMA.JOBS) |
| Policy tags | BigQuery > Policy tags (Data Catalog / Dataplex) |
| Remote models and connections | BigQuery > Explorer > dataset > Models; External connections |
| IAM | IAM & Admin > IAM |
| Budgets | Billing > Budgets and alerts |

## Gotchas hit in this project

| Symptom | Real cause | Lesson |
|---|---|---|
| Queries ran against `cloudshell-gca` | Gemini CLI injected its own project into `GOOGLE_CLOUD_PROJECT` | Guard scripts against unexpected projects |
| `Permission denied` from Gemini CLI | Default Cloud Shell auth lacked Gemini permissions | Pick the auth mode explicitly |
| Data policy creation failed | Project not in an organization | Governance features can depend on resource hierarchy |
| "Eligible paid billing account" error | Model not served in `us-west1` | Test endpoints directly before blaming billing |
| `gemini-embedding-2` failed | Not regional here; embedding function rejects global | Feature support differs per function and endpoint |
| Permission errors right after a grant | IAM propagation delay | Retry with backoff, but only for propagation errors |

## GCP data and AI services not used yet

| GCP service | What it does | Snowflake analogue | Status here |
|---|---|---|---|
| Pub/Sub | Event messaging | Kafka connector, Snowpipe Streaming source | Not planned |
| Dataflow | Managed Apache Beam (batch/stream ETL) | Snowpark, external Spark | Not planned |
| Cloud Composer | Managed Airflow orchestration | Tasks/DAGs, external Airflow | Candidate for scheduling |
| Cloud Run / Functions | Serverless containers / functions | Snowpark Container Services, external functions | Phase 8 UI host |
| Dataproc | Managed Spark/Hadoop | Snowpark, external Spark | Not planned |
| Datastream | CDC from databases into BigQuery | Openflow / partner CDC | Not planned |
| BigLake / Iceberg tables | Open table formats on GCS governed by BigQuery | Iceberg tables | Not planned |
| Analytics Hub | Data sharing and exchanges | Secure Data Sharing, Marketplace | Not planned |
| Row-level security | Row access policies | Row access policies | Candidate |
| BI Engine / Looker | In-memory BI acceleration / semantic BI | Search optimization, Sigma/Tableau | Not planned |
| CMEK, VPC Service Controls | Customer keys, data exfiltration perimeters | Tri-Secret Secure, network policies | Interview topic |
| BigQuery ML (trained models) | Train/evaluate/predict in SQL | Snowpark ML, Cortex ML functions | Phase 5 |
| Object tables | Query unstructured files in GCS from SQL | Directory tables | Phase 6 |
| Agent Development Kit (ADK), Agent Engine | Build and host agents | Cortex Agents | Phase 7 |
| Gen AI evaluation service | Score model outputs | Cortex evaluation tooling | Phase 7 |

## Certification angle
Concepts here map most closely to the **Google Cloud Professional Data Engineer** exam
(storage design, pipelines, governance, ML on BigQuery). Architect-level roles also expect
**Professional Cloud Architect** topics (resource hierarchy, IAM, networking). Check the
current official exam guides before planning; topics change.

## Practice drills (do in the console, then explain out loud)
1. Dry-run a November query on `fct_orders` with and without a date filter; explain the
   byte difference.
2. As the analyst account, try `SELECT email FROM c360_gold.dim_customer_360`; read the
   denial message and name the policy tag.
3. Open `c360_ai.text_model` details; find its endpoint and explain why it is global.
4. In `INFORMATION_SCHEMA.JOBS`, find the most expensive query this week and propose a fix.
5. Explain to a non-technical person why the project refused to merge two family members
   who share a phone.

## Interview question bank (architect level)

**Q1. Design a Customer 360 on GCP for a retailer coming from Snowflake.**
A: GCS landing by date, BigQuery bronze/silver/gold, Dataform for transforms and tests,
deterministic identity spine measured against labeled pairs, gold facts partitioned by
business date and clustered by customer, policy-tagged PII with role-based access, and
budget plus byte guardrails. Call out the org requirement for dynamic masking.

**Q2. How do you control BigQuery cost for 200 analysts?**
A: Partition and cluster large tables, require partition filters on big facts, per-user or
per-project query quotas, `maximum_bytes_billed` in tools, dry runs in CI, editions with
reservations for steady workloads, and INFORMATION_SCHEMA.JOBS dashboards for top spenders.

**Q3. How would you let analysts use customer data without seeing PII?**
A: Classify columns with policy tags; Fine-Grained Reader only for a small engineering
group; dynamic masking (in an organization) or masked columns; dataset-level IAM so raw
layers are invisible; prove it with a test identity.

**Q4. You need Gemini over BigQuery data in a region where the model is not served.**
A: Options: global endpoint (storage stays regional, inference may not), move or replicate
the dataset to a serving region, or use a regional model. Choose by data classification;
document the residency decision.

**Q5. How do you make an embedding pipeline safe and cheap?**
A: Incremental builds (embed only new or changed rows), retry only failed rows, PII
assertion before the model call, reduced dimensions where quality allows, budget alerts,
and model selection by regional smoke test.
