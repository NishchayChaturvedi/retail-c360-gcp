#!/usr/bin/env bash
# Retail Customer 360, Phase 3: AI foundation
#   setup    enable AI APIs, c360_ai dataset, Vertex AI connection + its IAM grant
#   budget   monthly billing budget alert (50/90/100%) before any model call
#   models   smoke-test candidate endpoints; create c360_ai.text_model + embedding_model
#   corpus   template-generated catalog + interactions -> GCS -> c360_silver
#   embed    Dataform (tag ai): incremental embeddings + corpus assertions
#   verify   counts, embedding dimensions, PII check, nearest-neighbour sanity
#
# Usage: ./run_phase3.sh [all|setup|budget|models|corpus|embed|verify]
# Note: maximum_bytes_billed caps BigQuery scan cost only. Model calls bill on Vertex AI
# per token/character; the budget alert is the guardrail for those.
set -euo pipefail
cd "$(dirname "$0")"
source scripts/common.sh

setup() {
  log "Project: ${PROJECT_ID} | Region: ${REGION}"
  gcloud services enable aiplatform.googleapis.com bigqueryconnection.googleapis.com \
    billingbudgets.googleapis.com cloudbilling.googleapis.com --project="${PROJECT_ID}"

  if ! "${BQ[@]}" show --dataset "${PROJECT_ID}:${AI_DATASET}" >/dev/null 2>&1; then
    "${BQ[@]}" mk --dataset --description="Retail C360 AI layer: remote models and embeddings" \
      "${PROJECT_ID}:${AI_DATASET}"
  fi

  if ! "${BQ[@]}" show --connection "${CONNECTION_REF}" >/dev/null 2>&1; then
    "${BQ[@]}" mk --connection --connection_type=CLOUD_RESOURCE "${CONNECTION_ID}"
  fi
  local sa
  sa="$("${BQ[@]}" show --connection --format=json "${CONNECTION_REF}" \
        | python3 -c 'import json,sys; print(json.load(sys.stdin)["cloudResource"]["serviceAccountId"])')"
  log "Connection service account: ${sa}"
  gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
    --member="serviceAccount:${sa}" --role="roles/aiplatform.user" --condition=None >/dev/null
  echo "Granted: ${sa} -> Vertex AI User"
}

budget() {
  local ba
  ba="$(gcloud billing projects describe "${PROJECT_ID}" --format='value(billingAccountName)')"
  ba="${ba#billingAccounts/}"
  if gcloud billing budgets list --billing-account="${ba}" --format='value(displayName)' \
      | grep -Fxq "${BUDGET_NAME}"; then
    log "Budget exists: ${BUDGET_NAME}"
  else
    gcloud billing budgets create --billing-account="${ba}" --display-name="${BUDGET_NAME}" \
      --budget-amount="${BUDGET_AMOUNT}" --filter-projects="projects/${PROJECT_ID}" \
      --threshold-rule=percent=0.5 --threshold-rule=percent=0.9 --threshold-rule=percent=1.0
  fi
  gcloud billing budgets list --billing-account="${ba}" \
    --format='table(displayName, amount.specifiedAmount.units, amount.specifiedAmount.currencyCode)'
}

models() {
  activate_venv
  python src/select_models.py --project "${PROJECT_ID}" --location "${REGION}" \
    --dataset "${AI_DATASET}" --connection "${CONNECTION_REF}" \
    --text "${TEXT_MODEL_CANDIDATES[@]}" --embed "${EMBED_MODEL_CANDIDATES[@]}" \
    --dims "${EMBED_DIMENSIONS}" --out "${MODELS_ENV}"
}

corpus() {
  activate_venv
  python src/generate_unstructured_corpus.py --project "${PROJECT_ID}" --location "${REGION}" \
    --dt "${DT}" --bucket "${BUCKET}"
  for t in product_catalog_rich customer_interactions; do
    log "Load c360_silver.${t}"
    "${BQ[@]}" load --replace --source_format=PARQUET "c360_silver.${t}" \
      "${BUCKET}/landing/corpus/dt=${DT}/${t}.parquet"
  done
}

embed() {
  run_dataform run ai
}

verify() {
  [[ -f "${MODELS_ENV}" ]] && { log "Models (${MODELS_ENV})"; cat "${MODELS_ENV}"; }
  run_sql sql/07_verify_ai.sql
}

case "${1:-all}" in
  setup) setup ;;
  budget) budget ;;
  models) models ;;
  corpus) corpus ;;
  embed) embed ;;
  verify) verify ;;
  all) setup; budget; models; corpus; embed; verify ;;
  *) echo "Unknown step: $1" >&2; exit 1 ;;
esac
