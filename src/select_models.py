#!/usr/bin/env python3
"""Create the Phase 3 remote models by smoke-testing candidate endpoints in order.

For each role (text, embedding), create c360_ai.<role>_model over the first candidate
endpoint that answers one test request from this region. Writes config/models.env.
A permission error right after setup usually means the connection's IAM grant is still
propagating, so the same candidate is retried before moving on.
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
    """True only for IAM propagation delays; billing/eligibility errors never self-heal."""
    t = str(e).lower()
    if "billing account" in t or "terms and policies" in t:
        return False
    return isinstance(e, (gexc.Forbidden, gexc.PermissionDenied)) or "permission" in t


def is_billing(e: Exception) -> bool:
    t = str(e).lower()
    return "billing account" in t or "terms and policies" in t


def try_candidate(client, dataset, model, conn, endpoint, test_sql, ok) -> tuple[bool, str]:
    for attempt in range(1, 6):
        try:
            q(client, f"CREATE OR REPLACE MODEL `{dataset}.{model}` REMOTE WITH CONNECTION `{conn}` "
                      f"OPTIONS (ENDPOINT = '{endpoint}')")
            rows = q(client, test_sql.format(model=f"{dataset}.{model}"))
            return ok(rows), str(rows)[:200]
        except Exception as e:  # noqa: BLE001
            if is_billing(e):
                raise SystemExit(
                    "Vertex AI refused the call: the billing account is not eligible (usually a Free Trial "
                    "account).\nUpgrade it at console.cloud.google.com/billing (Activate full account), then "
                    f"rerun ./run_phase3.sh models.\nDetail: {str(e).splitlines()[0][:300]}")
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
                 "SELECT ml_generate_text_llm_result AS result, ml_generate_text_status AS status "
                 "FROM ML.GENERATE_TEXT(MODEL `{model}`, (SELECT 'Reply with the single word OK.' AS prompt), "
                 "STRUCT(TRUE AS flatten_json_output, 256 AS max_output_tokens))",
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
        for endpoint in candidates:
            passed, detail = try_candidate(client, a.dataset, model, a.connection, endpoint, sql, ok)
            print(f"   {'PASS' if passed else 'FAIL'}  {endpoint}  [{detail}]")
            if passed:
                chosen[role] = endpoint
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
