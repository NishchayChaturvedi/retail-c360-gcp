#!/usr/bin/env bash
# Retail Customer 360, Phase 1: GCP guardrails -> data -> bronze -> silver -> gold -> verify
#
# Usage: ./run_phase1.sh [all|setup|generate|bronze|transform|verify]
# Idempotent: every step can be rerun safely.
set -euo pipefail
cd "$(dirname "$0")"

PROJECT_ID="${GOOGLE_CLOUD_PROJECT:-$(gcloud config get-value project 2>/dev/null || true)}"
if [[ -z "${PROJECT_ID}" || "${PROJECT_ID}" == "(unset)" ]]; then
  echo "No GCP project. Set GOOGLE_CLOUD_PROJECT or run: gcloud config set project <id>" >&2
  exit 1
fi
export GOOGLE_CLOUD_PROJECT="${PROJECT_ID}"
REGION="us-west1"
BUCKET="gs://${PROJECT_ID}-retail-c360-raw"
DT="2026-12-07"
LANDING="${BUCKET}/landing/dt=${DT}"
TABLE_TTL_SECONDS=2592000                  # 30 days
MAX_BYTES_BILLED=1000000000                 # 1 GB cap per query (cost guardrail)
BQ=(bq --project_id="${PROJECT_ID}" --location="${REGION}")
TABLES=(crm_customers products orders order_items)

log() { printf '\n== %s\n' "$*"; }

setup() {
  log "Project: ${PROJECT_ID} | Region: ${REGION}"
  gcloud services enable bigquery.googleapis.com storage.googleapis.com --project="${PROJECT_ID}"

  if gcloud storage buckets describe "${BUCKET}" --project="${PROJECT_ID}" >/dev/null 2>&1; then
    log "Bucket exists: ${BUCKET}"
  else
    gcloud storage buckets create "${BUCKET}" --project="${PROJECT_ID}" --location="${REGION}" \
      --uniform-bucket-level-access --public-access-prevention
  fi

  for ds in c360_bronze c360_silver c360_gold; do
    if "${BQ[@]}" show --dataset "${PROJECT_ID}:${ds}" >/dev/null 2>&1; then
      log "Dataset exists: ${ds}"
    else
      "${BQ[@]}" mk --dataset --default_table_expiration="${TABLE_TTL_SECONDS}" \
        --description="Retail C360 ${ds#c360_} layer" "${PROJECT_ID}:${ds}"
    fi
  done
}

generate() {
  log "Generating data and uploading to ${LANDING}/"
  [[ -d .venv ]] || python3 -m venv .venv
  # shellcheck disable=SC1091
  source .venv/bin/activate
  pip install -q -r requirements.txt
  python src/generate_retail_data.py --dt "${DT}" --bucket "${BUCKET}"
  gcloud storage ls -l "${LANDING}/"
}

bronze() {
  for t in "${TABLES[@]}"; do
    log "Bronze load: ${t}"
    "${BQ[@]}" load --replace --source_format=PARQUET "c360_bronze._stg_${t}" "${LANDING}/${t}.parquet"
    "${BQ[@]}" query --use_legacy_sql=false --maximum_bytes_billed="${MAX_BYTES_BILLED}" \
      "CREATE OR REPLACE TABLE c360_bronze.${t} AS
       SELECT *, CURRENT_TIMESTAMP() AS _ingested_at, '${LANDING}/${t}.parquet' AS _source_file
       FROM c360_bronze._stg_${t}"
    "${BQ[@]}" rm -f -t "c360_bronze._stg_${t}"
  done
}

run_sql() {
  log "Running $1"
  "${BQ[@]}" query --use_legacy_sql=false --maximum_bytes_billed="${MAX_BYTES_BILLED}" < "$1"
}

transform() {
  run_sql sql/01_silver_identity_map.sql
  run_sql sql/03_gold_fct_orders.sql          # 02 reads fct_orders, so 03 runs first
  run_sql sql/02_gold_dim_customer_360.sql
}

verify() {
  log "Row counts"
  "${BQ[@]}" --format=pretty query --use_legacy_sql=false < sql/04_verify_row_counts.sql
  log "Quality checks"
  "${BQ[@]}" --format=pretty query --use_legacy_sql=false --max_rows=100 < sql/05_verify_quality.sql
}

case "${1:-all}" in
  setup) setup ;;
  generate) generate ;;
  bronze) bronze ;;
  transform) transform ;;
  verify) verify ;;
  all) setup; generate; bronze; transform; verify ;;
  *) echo "Unknown step: $1" >&2; exit 1 ;;
esac
