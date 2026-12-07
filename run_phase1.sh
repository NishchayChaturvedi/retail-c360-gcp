#!/usr/bin/env bash
# Retail Customer 360, Phase 1: GCP setup -> data -> bronze -> Dataform transforms -> verify
#
# Usage: ./run_phase1.sh [all|setup|generate|bronze|transform|verify]
# Idempotent: every step can be rerun safely.
# Since Phase 2, transforms live in dataform/ (source of truth); sql/ holds verification only.
set -euo pipefail
cd "$(dirname "$0")"
source scripts/common.sh

TABLES=(crm_customers products orders order_items)

setup() {
  log "Project: ${PROJECT_ID} | Region: ${REGION}"
  gcloud services enable bigquery.googleapis.com storage.googleapis.com --project="${PROJECT_ID}"

  if gcloud storage buckets describe "${BUCKET}" --project="${PROJECT_ID}" >/dev/null 2>&1; then
    log "Bucket exists: ${BUCKET}"
  else
    gcloud storage buckets create "${BUCKET}" --project="${PROJECT_ID}" --location="${REGION}" \
      --uniform-bucket-level-access --public-access-prevention
  fi

  # Bronze expires after 30 days (rebuildable from GCS). Silver and gold have no expiration.
  for ds in c360_bronze c360_silver c360_gold; do
    if "${BQ[@]}" show --dataset "${PROJECT_ID}:${ds}" >/dev/null 2>&1; then
      log "Dataset exists: ${ds}"
    else
      local ttl=0
      [[ "${ds}" == "c360_bronze" ]] && ttl="${BRONZE_TABLE_TTL_SECONDS}"
      "${BQ[@]}" mk --dataset --default_table_expiration="${ttl}" \
        --description="Retail C360 ${ds#c360_} layer" "${PROJECT_ID}:${ds}"
    fi
  done
}

generate() {
  log "Generating data and uploading to ${LANDING}/"
  activate_venv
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

transform() {
  run_dataform run core
}

verify() {
  run_sql sql/04_verify_row_counts.sql
  run_sql sql/05_verify_quality.sql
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
