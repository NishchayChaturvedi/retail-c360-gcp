#!/usr/bin/env python3
"""Create PII policy tags and access bindings for the Customer 360 (idempotent).

  Taxonomy  c360_pii_taxonomy (us-west1, fine-grained access control ON)
    HIGH_PII                      parent; Fine-Grained Reader -> --user (sees raw values)
      PII_EMAIL, PII_PHONE, PII_NAME_ADDRESS, PII_DOB   leaf tags applied by Dataform
  Dataset READER on c360_gold     -> --analyst-sa (no access to bronze or silver)

Column-level security: anyone without Fine-Grained Reader is denied the tagged columns and
uses the untagged masked copies (email_masked, phone_last4, birth_year) built by Dataform.

Dynamic data masking (data policies + Masked Reader) is attempted too. BigQuery only allows
data policies in projects that belong to a Google Cloud organization; without one, the step
is skipped with a note and the static masked columns remain the analyst path.

Writes the leaf policy tag resource names to config/governance.env for Dataform compile vars.
"""
from __future__ import annotations

import argparse
from pathlib import Path

import google.auth
from google.auth.transport.requests import AuthorizedSession
from google.cloud import bigquery

DC = "https://datacatalog.googleapis.com/v1"
DP = "https://bigquerydatapolicy.googleapis.com/v1"
TAXONOMY = "c360_pii_taxonomy"
PARENT_TAG = "HIGH_PII"
LEAVES = {  # tag display name -> (env var, data policy id, masking rule)
    "PII_EMAIL": ("PII_EMAIL_TAG", "c360_pii_email_mask", "EMAIL_MASK"),
    "PII_PHONE": ("PII_PHONE_TAG", "c360_pii_phone_mask", "LAST_FOUR_CHARACTERS"),
    "PII_NAME_ADDRESS": ("PII_NAME_ADDRESS_TAG", "c360_pii_name_address_mask", "DEFAULT_MASKING_VALUE"),
    "PII_DOB": ("PII_DOB_TAG", "c360_pii_dob_mask", "DATE_YEAR_MASK"),
}


class Api:
    def __init__(self, project: str):
        creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
        self.s = AuthorizedSession(creds)
        self.s.headers["x-goog-user-project"] = project

    def call(self, method: str, url: str, body: dict | None = None, ok404: bool = False) -> dict | None:
        r = self.s.request(method, url, json=body)
        if ok404 and r.status_code == 404:
            return None
        if r.status_code >= 400:
            raise SystemExit(f"{method} {url} -> {r.status_code}: {r.text}")
        return r.json() if r.text else {}

    def add_binding(self, resource_url: str, role: str, member: str) -> None:
        policy = self.call("POST", f"{resource_url}:getIamPolicy", {}) or {}
        bindings = policy.setdefault("bindings", [])
        b = next((x for x in bindings if x["role"] == role), None)
        if b is None:
            bindings.append({"role": role, "members": [member]})
        elif member in b["members"]:
            print(f"   = {role} already has {member}")
            return
        else:
            b["members"].append(member)
        self.call("POST", f"{resource_url}:setIamPolicy", {"policy": policy})
        print(f"   + {role} -> {member}")


def ensure_taxonomy(api: Api, parent: str) -> str:
    found = api.call("GET", f"{DC}/{parent}/taxonomies").get("taxonomies", [])
    for t in found:
        if t["displayName"] == TAXONOMY:
            print(f"== Taxonomy exists: {t['name']}")
            return t["name"]
    t = api.call("POST", f"{DC}/{parent}/taxonomies", {
        "displayName": TAXONOMY,
        "description": "Retail Customer 360 PII classification",
        "activatedPolicyTypes": ["FINE_GRAINED_ACCESS_CONTROL"],
    })
    print(f"== Taxonomy created: {t['name']}")
    return t["name"]


def ensure_tags(api: Api, taxonomy: str) -> dict[str, str]:
    existing = {t["displayName"]: t["name"]
                for t in api.call("GET", f"{DC}/{taxonomy}/policyTags").get("policyTags", [])}

    def ensure(name: str, parent_tag: str | None) -> str:
        if name in existing:
            return existing[name]
        body = {"displayName": name}
        if parent_tag:
            body["parentPolicyTag"] = parent_tag
        tag = api.call("POST", f"{DC}/{taxonomy}/policyTags", body)
        print(f"   + policy tag {name}")
        return tag["name"]

    tags = {PARENT_TAG: ensure(PARENT_TAG, None)}
    for leaf in LEAVES:
        tags[leaf] = ensure(leaf, tags[PARENT_TAG])
    return tags


def ensure_data_policies(api: Api, parent: str, tags: dict[str, str]) -> list[str]:
    """Returns data policy URLs, or [] when the project has no organization."""
    names = []
    for leaf, (_, dp_id, rule) in LEAVES.items():
        url = f"{DP}/{parent}/dataPolicies/{dp_id}"
        if api.call("GET", url, ok404=True) is None:
            r = api.s.post(f"{DP}/{parent}/dataPolicies", json={
                "dataPolicyId": dp_id,
                "dataPolicyType": "DATA_MASKING_POLICY",
                "policyTag": tags[leaf],
                "dataMaskingPolicy": {"predefinedExpression": rule},
            })
            if r.status_code == 400 and "organization" in r.text:
                print("   ! Dynamic masking unavailable: data policies require the project to belong "
                      "to a Google Cloud organization.\n"
                      "     Using column-level security + static masked columns instead (see ADR 002).")
                return []
            if r.status_code >= 400:
                raise SystemExit(f"POST dataPolicies -> {r.status_code}: {r.text}")
            print(f"   + data policy {dp_id} ({rule}) on {leaf}")
        else:
            print(f"   = data policy {dp_id} exists")
        names.append(url)
    return names


def grant_gold_reader(project: str, location: str, sa: str) -> None:
    client = bigquery.Client(project=project, location=location)
    ds = client.get_dataset(f"{project}.c360_gold")
    entries = list(ds.access_entries)
    if any(e.entity_id == sa and e.role == "READER" for e in entries):
        print(f"   = c360_gold READER already has {sa}")
        return
    entries.append(bigquery.AccessEntry(role="READER", entity_type="userByEmail", entity_id=sa))
    ds.access_entries = entries
    client.update_dataset(ds, ["access_entries"])
    print(f"   + c360_gold READER -> {sa}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True)
    ap.add_argument("--location", default="us-west1")
    ap.add_argument("--user", required=True, help="email of the engineer who sees raw PII")
    ap.add_argument("--analyst-sa", required=True)
    ap.add_argument("--out", default="config/governance.env")
    a = ap.parse_args()

    api = Api(a.project)
    parent = f"projects/{a.project}/locations/{a.location}"
    taxonomy = ensure_taxonomy(api, parent)
    print("== Policy tags")
    tags = ensure_tags(api, taxonomy)
    print("== Data policies (masking rules)")
    policies = ensure_data_policies(api, parent, tags)
    print("== Access")
    api.add_binding(f"{DC}/{tags[PARENT_TAG]}", "roles/datacatalog.categoryFineGrainedReader",
                    f"user:{a.user}")
    for url in policies:
        api.add_binding(url, "roles/bigquerydatapolicy.maskedReader", f"serviceAccount:{a.analyst_sa}")
    grant_gold_reader(a.project, a.location, a.analyst_sa)

    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    mode = "dynamic" if policies else "static"
    out.write_text("".join(f"{env}={tags[leaf]}\n" for leaf, (env, _, _) in LEAVES.items())
                   + f"MASKING_MODE={mode}\n")
    print(f"== Masking mode: {mode}")
    print(f"== Wrote {out}")


if __name__ == "__main__":
    main()
