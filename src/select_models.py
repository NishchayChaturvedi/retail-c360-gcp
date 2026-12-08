#!/usr/bin/env python3
"""Create the Phase 3 remote models by smoke-testing candidate endpoints in order.

For each role (text, embedding) and each candidate model ID, try two endpoints:
  1. global:   https://aiplatform.googleapis.com/v1/projects/P/locations/global/publishers/google/models/ID
  2. regional: the short ID (BigQuery picks the endpoint for the dataset's location)
and keep the first that answers one test request. Writes config/models.env.

Finding (2026-12-07): gemini-3.8-flash is not served in us-west1 but answers on the global
endpoint. BigQuery surfaced the regional failure as "Access requires an eligible paid
billing account in a supported region", so that message is treated as "try the next
endpoint", not as a billing problem. Only true IAM propagation errors are retried.
"""
from __future__ import annotations

import argparse
import time
from pathlib import Path

from google.api_core import exceptions as gexc
from google.cloud import bigquery

MAX_BYTES = 1_000_000_000


def q(client: bigquery.Client, sql: str) -> list[dict]:
    cfg = bigquery.QueryJobConfig(maximum_bytes_billed=MAX_BYTES)
    return [dict(r) for r in client.query(sql, job_config=cfg).result()]


def is_permission(e: Exception) -> bool:
    """True only for IAM propagation delays. The 'eligible paid billing account in a
    supported region' error means the model is not served at that endpoint: never retry."""
    t = str(e).lower()
    if "billing account" in t or "terms and policies" in t or "not found" in t:
        return False
    return isinstance(e, (gexc.Forbidden, gexc.PermissionDenied)) or "permission" in t


def endpoints(project: str, model_id: str) -> list[str]:
    return [f"https://aiplatform.googleapis.com/v1/projects/{project}/locations/global/publishers/google/models/{model_id}",
            model_id]


def try_candidate(client, dataset, model, conn, endpoint, test_sql, ok) -> tuple[bool, str]:
    for attempt in range(1, 6):
        try:
            q(client, f"CREATE OR REPLACE MODEL `{dataset}.{model}` REMOTE WITH CONNECTION `{conn}` "
                      f"OPTIONS (ENDPOINT = '{endpoint}')")
            rows = q(client, test_sql.format(model=f"{dataset}.{model}"))
            return ok(rows), str(rows)[:200]
        except Exception as e:  # noqa: BLE001
            if is_permission(e) and attempt < 5:
                print(f"   {endpoint}: permission not active yet; retry {attempt}/4 in 45s")
                time.sleep(45)
                continue
            return False, str(e).splitlines()[0][:400]
    return False, "exhausted retries"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True)
    ap.add_argument("--location", default="us-west1")
    ap.add_argument("--dataset", default="c360_ai")
    ap.add_argument("--connection", required=True, help="project.region.connection_id")
    ap.add_argument("--text", nargs="+", required=True)
    ap.add_argument("--embed", nargs="+", required=True)
    ap.add_argument("--dims", type=int, default=768)
    ap.add_argument("--out", default="config/models.env")
    a = ap.parse_args()
    client = bigquery.Client(project=a.project, location=a.location)

    roles = {
        "TEXT": ("text_model", a.text,
                 # AI.GENERATE_TEXT: the only text function that supports the global endpoint
                 "SELECT status FROM AI.GENERATE_TEXT(MODEL `{model}`, "
                 "(SELECT 'Reply with the single word OK.' AS prompt), STRUCT(256 AS max_output_tokens))",
                 lambda rows: len(rows) == 1 and rows[0]["status"] == ""),
        "EMBED": ("embedding_model", a.embed,
                  "SELECT ARRAY_LENGTH(embedding) AS dims, status "
                  "FROM AI.GENERATE_EMBEDDING(MODEL `{model}`, (SELECT 'waterproof hiking boots' AS content), "
                  f"STRUCT('RETRIEVAL_DOCUMENT' AS task_type, {a.dims} AS output_dimensionality))",
                  lambda rows: len(rows) == 1 and rows[0]["status"] == "" and rows[0]["dims"] == a.dims),
    }
    chosen = {}
    for role, (model, candidates, sql, ok) in roles.items():
        print(f"== {role} model -> {a.dataset}.{model}")
        for model_id in candidates:
            for endpoint in endpoints(a.project, model_id):
                passed, detail = try_candidate(client, a.dataset, model, a.connection, endpoint, sql, ok)
                label = "global" if endpoint.startswith("https://") else "regional"
                print(f"   {'PASS' if passed else 'FAIL'}  {model_id} ({label})  [{detail}]")
                if passed:
                    chosen[role] = endpoint
                    break
            if role in chosen:
                break
        if role not in chosen:
            raise SystemExit(f"No {role.lower()} model answered from {a.location}; see failures above.")

    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(f"TEXT_MODEL_ENDPOINT={chosen['TEXT']}\nEMBED_MODEL_ENDPOINT={chosen['EMBED']}\n"
                   f"EMBED_DIMENSIONS={a.dims}\n")
    print(f"== Wrote {out}: text={chosen['TEXT']} embed={chosen['EMBED']} dims={a.dims}")


if __name__ == "__main__":
    main()
