#!/usr/bin/env bash
# Retail Customer 360, Phase 2: hardening and governance
#   setup       enable governance APIs, remove expiration on silver/gold, analyst test SA
#   governance  PII taxonomy, policy tags, masking rules, access bindings
#   transform   Dataform run (silver + gold + assertions) with policy tags applied
#   masking     prove engineer sees raw PII and analyst sees masked PII
#   benchmark   identity precision/recall vs ground truth -> docs/identity_resolution_benchmark.md
#   verify      row counts, quality checks, governance checks
#
# Usage: ./run_phase2.sh [all|setup|governance|transform|masking|benchmark|verify]
set -euo pipefail
cd "$(dirname "$0")"
source scripts/common.sh

USER_EMAIL="$(gcloud config get-value account 2>/dev/null)"

setup() {
  log "Project: ${PROJECT_ID} | User: ${USER_EMAIL}"
  gcloud services enable datacatalog.googleapis.com bigquerydatapolicy.googleapis.com \
    iam.googleapis.com iamcredentials.googleapis.com --project="${PROJECT_ID}"

  log "Expiration: bronze keeps 30 days; silver, gold, assertions have none"
  for ds in c360_silver c360_gold; do
    "${BQ[@]}" update --default_table_expiration 0 "${PROJECT_ID}:${ds}"
  done
  if ! "${BQ[@]}" show --dataset "${PROJECT_ID}:c360_assertions" >/dev/null 2>&1; then
    "${BQ[@]}" mk --dataset --description="Dataform assertion views" "${PROJECT_ID}:c360_assertions"
  fi

  log "Analyst test service account: ${ANALYST_SA}"
  if ! gcloud iam service-accounts describe "${ANALYST_SA}" --project="${PROJECT_ID}" >/dev/null 2>&1; then
    gcloud iam service-accounts create "${ANALYST_SA_NAME}" --project="${PROJECT_ID}" \
      --display-name="C360 analyst (masking test, no raw PII)"
  fi
  gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
    --member="serviceAccount:${ANALYST_SA}" --role="roles/bigquery.jobUser" --condition=None >/dev/null
  gcloud iam service-accounts add-iam-policy-binding "${ANALYST_SA}" --project="${PROJECT_ID}" \
    --member="user:${USER_EMAIL}" --role="roles/iam.serviceAccountTokenCreator" >/dev/null
  echo "Granted: analyst SA -> BigQuery Job User; ${USER_EMAIL} -> Token Creator on analyst SA"
}

governance() {
  activate_venv
  python src/setup_governance.py --project "${PROJECT_ID}" --location "${REGION}" \
    --user "${USER_EMAIL}" --analyst-sa "${ANALYST_SA}" --out "${GOVERNANCE_ENV}"
}

transform() {
  run_dataform run core
}

masking() {
  activate_venv
  python src/verify_masking.py --project "${PROJECT_ID}" --location "${REGION}" --analyst-sa "${ANALYST_SA}"
}

benchmark() {
  activate_venv
  python src/evaluate_identity_resolution.py --project "${PROJECT_ID}" --location "${REGION}"
}

verify() {
  run_sql sql/04_verify_row_counts.sql
  run_sql sql/05_verify_quality.sql
  run_sql sql/06_verify_governance.sql
}

case "${1:-all}" in
  setup) setup ;;
  governance) governance ;;
  transform) transform ;;
  masking) masking ;;
  benchmark) benchmark ;;
  verify) verify ;;
  all) setup; governance; transform; masking; benchmark; verify ;;
  *) echo "Unknown step: $1" >&2; exit 1 ;;
esac
