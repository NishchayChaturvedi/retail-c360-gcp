#!/usr/bin/env bash
# Shared settings and helpers for run_phase*.sh. Source, do not execute.

# Project guard: default to the lab project; never run against Gemini CLI's
# Cloud Shell project (cloudshell-gca), which Gemini injects into GOOGLE_CLOUD_PROJECT.
PROJECT_ID="${GOOGLE_CLOUD_PROJECT:-retail-c360-lab}"
if [[ -z "${PROJECT_ID}" || "${PROJECT_ID}" == "(unset)" || "${PROJECT_ID}" == cloudshell-* ]]; then
  echo "Refusing to run against project '${PROJECT_ID}'. Run: export GOOGLE_CLOUD_PROJECT=retail-c360-lab" >&2
  exit 1
fi
export GOOGLE_CLOUD_PROJECT="${PROJECT_ID}"

REGION="us-west1"
BUCKET="gs://${PROJECT_ID}-retail-c360-raw"
DT="2026-12-07"
LANDING="${BUCKET}/landing/dt=${DT}"
BRONZE_TABLE_TTL_SECONDS=2592000          # bronze only: 30 days, rebuildable from GCS
MAX_BYTES_BILLED=1000000000               # 1 GB cap on every bq query this repo issues
ANALYST_SA_NAME="c360-analyst-test"
ANALYST_SA="${ANALYST_SA_NAME}@${PROJECT_ID}.iam.gserviceaccount.com"
DATAFORM_VERSION="3.0.0"                  # must match dataform/workflow_settings.yaml
GOVERNANCE_ENV="config/governance.env"    # policy tag IDs written by src/setup_governance.py
BQ=(bq --project_id="${PROJECT_ID}" --location="${REGION}")

log() { printf '\n== %s\n' "$*"; }

activate_venv() {
  [[ -d .venv ]] || python3 -m venv .venv
  # shellcheck disable=SC1091
  source .venv/bin/activate
  pip install -q -r requirements.txt
}

run_sql() {
  log "Running $1"
  "${BQ[@]}" --format=pretty query --use_legacy_sql=false --max_rows=200 \
    --maximum_bytes_billed="${MAX_BYTES_BILLED}" < "$1"
}

# Dataform CLI with Application Default Credentials. Policy tag IDs are passed as
# compile vars when config/governance.env exists, so tags survive every rebuild.
run_dataform() {
  local action="${1:-run}"
  printf '{"projectId": "%s", "location": "%s"}\n' "${PROJECT_ID}" "${REGION}" > dataform/.df-credentials.json
  local vars=""
  if [[ -f "${GOVERNANCE_ENV}" ]]; then
    # shellcheck disable=SC1090
    source "${GOVERNANCE_ENV}"
    vars="--vars=pii_email_tag=${PII_EMAIL_TAG},pii_phone_tag=${PII_PHONE_TAG},pii_name_address_tag=${PII_NAME_ADDRESS_TAG},pii_dob_tag=${PII_DOB_TAG}"
  else
    echo "Note: ${GOVERNANCE_ENV} not found; building tables without policy tags." >&2
  fi
  log "Dataform ${action}"
  if [[ "${action}" == "compile" ]]; then
    npx --yes "@dataform/cli@${DATAFORM_VERSION}" compile dataform ${vars}
  else
    npx --yes "@dataform/cli@${DATAFORM_VERSION}" run dataform ${vars}
  fi
}
