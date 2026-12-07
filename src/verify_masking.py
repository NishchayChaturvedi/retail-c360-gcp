#!/usr/bin/env python3
"""Prove PII protection by querying as two identities.

  engineer  your Application Default Credentials (Fine-Grained Reader on HIGH_PII)
  analyst   impersonated test service account (c360_gold READER + Job User, no tag access)

Checks
  1. Engineer reads raw email/phone from c360_gold.dim_customer_360.
  2. Analyst is DENIED the raw, policy-tagged email column (column-level security).
  3. Analyst reads c360_gold.dim_customer_360_analyst, and its masked fields match the
     engineer's raw values (same domain, same last four digits, same birth year).
  4. Analyst is denied c360_bronze (dataset IAM).

Exit code 1 if any check fails. Every query is capped at 1 GB billed.
"""
from __future__ import annotations

import argparse
import sys
import time

import google.auth
import google.auth.exceptions
from google.api_core import exceptions as gexc
from google.auth import impersonated_credentials
from google.cloud import bigquery

MAX_BYTES = 1_000_000_000
SCOPES = ["https://www.googleapis.com/auth/cloud-platform"]
DENIED = (gexc.Forbidden, gexc.PermissionDenied, gexc.NotFound)

RAW_SQL = """
SELECT master_customer_id, email, phone, birth_date
FROM `{p}.c360_gold.dim_customer_360`
WHERE email IS NOT NULL AND phone IS NOT NULL AND birth_date IS NOT NULL
ORDER BY master_customer_id LIMIT 3
"""
RAW_EMAIL_SQL = "SELECT email FROM `{p}.c360_gold.dim_customer_360` LIMIT 1"
ANALYST_SQL = """
SELECT master_customer_id, email_masked, phone_last4, birth_year
FROM `{p}.c360_gold.dim_customer_360_analyst`
WHERE master_customer_id IN UNNEST(@ids)
"""
BRONZE_SQL = "SELECT email FROM `{p}.c360_bronze.crm_customers` LIMIT 1"


def run(client: bigquery.Client, sql: str, ids: list[str] | None = None) -> list[dict]:
    cfg = bigquery.QueryJobConfig(maximum_bytes_billed=MAX_BYTES)
    if ids is not None:
        cfg.query_parameters = [bigquery.ArrayQueryParameter("ids", "STRING", ids)]
    return [dict(r) for r in client.query(sql, job_config=cfg).result()]


def with_retry(fn, label: str, attempts: int = 6, wait: int = 30):
    """New IAM bindings can take a minute or two to propagate."""
    for i in range(1, attempts + 1):
        try:
            return fn()
        except (gexc.Forbidden, gexc.PermissionDenied, google.auth.exceptions.RefreshError) as e:
            if i == attempts:
                raise
            print(f"   {label}: access not active yet ({type(e).__name__}); retry {i}/{attempts - 1} in {wait}s")
            time.sleep(wait)


def expect_denied(client: bigquery.Client, sql: str) -> tuple[bool, str]:
    try:
        run(client, sql)
        return False, "query succeeded"
    except DENIED as e:
        return True, str(e).splitlines()[0][:160]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True)
    ap.add_argument("--location", default="us-west1")
    ap.add_argument("--analyst-sa", required=True)
    a = ap.parse_args()
    p = a.project

    src, _ = google.auth.default(scopes=SCOPES)
    engineer = bigquery.Client(project=p, location=a.location, credentials=src)
    analyst = bigquery.Client(project=p, location=a.location, credentials=impersonated_credentials.Credentials(
        source_credentials=src, target_principal=a.analyst_sa, target_scopes=SCOPES, lifetime=900))

    checks: list[tuple[str, bool, str]] = []

    raw = with_retry(lambda: run(engineer, RAW_SQL.format(p=p)), "engineer")
    print("\nEngineer (Fine-Grained Reader), base table:")
    for r in raw:
        print(f"   {r['master_customer_id']} | {r['email']} | {r['phone']} | {r['birth_date']}")
    checks.append(("engineer reads raw tagged columns", len(raw) == 3, f"{len(raw)} rows"))

    ids = [r["master_customer_id"] for r in raw]
    masked = with_retry(lambda: run(analyst, ANALYST_SQL.format(p=p), ids), "analyst")
    print("\nAnalyst (no tag access), analyst view, same customers:")
    for m in masked:
        print(f"   {m['master_customer_id']} | {m['email_masked']} | ...{m['phone_last4']} | {m['birth_year']}")
    by_id = {m["master_customer_id"]: m for m in masked}
    ok = len(by_id) == len(raw) and all(
        by_id[r["master_customer_id"]]["email_masked"] == "XXXXX@" + r["email"].split("@")[1]
        and by_id[r["master_customer_id"]]["phone_last4"] == r["phone"][-4:]
        and by_id[r["master_customer_id"]]["birth_year"] == r["birth_date"].year
        for r in raw)
    checks.append(("analyst view returns masked values consistent with raw", ok, f"{len(masked)} rows"))

    denied, msg = expect_denied(analyst, RAW_EMAIL_SQL.format(p=p))
    checks.append(("analyst denied raw email column (column-level security)", denied, msg))
    denied, msg = expect_denied(analyst, BRONZE_SQL.format(p=p))
    checks.append(("analyst denied c360_bronze (dataset IAM)", denied, msg))

    print("\nChecks")
    for name, passed, detail in checks:
        print(f"   {'PASS' if passed else 'FAIL'}  {name}  [{detail}]")
    sys.exit(0 if all(c[1] for c in checks) else 1)


if __name__ == "__main__":
    main()
