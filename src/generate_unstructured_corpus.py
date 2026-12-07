#!/usr/bin/env python3
"""Generate the Phase 3 unstructured corpus from templates (no LLM calls; free and repeatable).

Outputs (Parquet to data/landing/corpus/dt=<dt>/, then gs://<bucket>/landing/corpus/dt=<dt>/):
  product_catalog_rich.parquet    1,000 SKUs: material, fit, care, use case, season, description
  customer_interactions.parquet   5,000 rows: RETURN_NARRATIVE (from real return lines in
                                  c360_gold.fct_orders), PRODUCT_REVIEW, SUPPORT_CHAT

Planted facts are chosen from the real data so text and numbers agree:
  RUNS_SMALL      apparel/footwear SKUs with the most DID_NOT_FIT returns
  QUALITY_DEFECT  SKUs with the most DAMAGED returns
  HIGHLY_RATED    best-selling SKUs with no returns
Each fact and the interaction IDs that support it go to data/_truth/corpus_facts.jsonl
(local, gitignored) for grading retrieval and answers in Phase 6.

Text contains no names, emails or phone numbers. Every query is capped at 1 GB billed.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd

SEED = 20261208
N_INTERACTIONS = 5_000
N_RETURN_NARRATIVES = 1_800
N_REVIEWS = 2_000
N_RUNS_SMALL, N_DEFECT, N_HIGHLY_RATED = 15, 10, 10
MAX_BYTES = 1_000_000_000

MATERIALS = {
    "Apparel": ["organic cotton", "cotton-modal blend", "linen", "recycled polyester", "merino wool", "stretch denim"],
    "Footwear": ["full-grain leather", "suede", "knit mesh", "canvas", "vegan leather"],
    "Home": ["percale cotton", "sateen cotton", "bamboo viscose", "stoneware", "acacia wood", "stainless steel"],
    "Beauty": ["fragrance-free formula", "plant-based formula", "mineral formula", "vitamin C serum base"],
    "Accessories": ["pebbled leather", "sterling silver", "gold-plated brass", "nylon twill", "stainless steel"],
    "Toys": ["FSC-certified wood", "BPA-free plastic", "plush polyester", "recycled cardboard"],
}
USE_CASES = {
    "Apparel": ["everyday wear", "office", "weekend layering", "travel", "warm-weather days", "workouts"],
    "Footwear": ["all-day walking", "office", "running", "rainy commutes", "weekend wear"],
    "Home": ["guest rooms", "everyday cooking", "small apartments", "gifting", "entertaining"],
    "Beauty": ["sensitive skin", "daily routine", "evening routine", "travel kits"],
    "Accessories": ["everyday carry", "gifting", "formal events", "travel"],
    "Toys": ["ages 3 and up", "family game night", "travel play", "learning through play"],
}
SEASONS = ["all season", "spring/summer", "fall/winter", "holiday"]
CARE = {
    "Apparel": ["machine wash cold, tumble dry low", "hand wash, lay flat to dry", "dry clean only"],
    "Footwear": ["wipe clean with a damp cloth", "use a suede brush", "spot clean only"],
    "Home": ["machine wash warm", "dishwasher safe", "hand wash only", "wipe clean"],
    "Beauty": ["store below 25C", "keep away from direct sunlight"],
    "Accessories": ["store in the dust bag", "polish with a soft cloth"],
    "Toys": ["wipe clean", "surface wash only"],
}
FIT = {"Apparel": ["regular fit", "relaxed fit", "slim fit", "true to size"],
       "Footwear": ["true to size", "standard width", "wide width available"]}

RETURN_TEXT = {
    "DID_NOT_FIT": ["The fit was not right for me, so I am returning it.",
                    "Returning because the size did not work.",
                    "It did not fit the way I expected."],
    "DAMAGED": ["The item arrived damaged.", "It had a defect when I opened the package.",
                "The product was damaged on arrival."],
    "CHANGED_MIND": ["I changed my mind about this purchase.", "Decided I did not need it after all.",
                     "Found something that suits me better."],
    "NOT_AS_DESCRIBED": ["The color looked different from the photos.",
                         "The material was not what the listing described.",
                         "It did not match the product description."],
    "LATE_DELIVERY": ["It arrived too late for the event I bought it for.",
                      "Delivery took longer than promised so I no longer need it."],
}
RUNS_SMALL_TEXT = ["It runs a full size small; I normally wear my usual size and could not get it on comfortably.",
                   "Sizing runs small. Size up if you order this one.",
                   "Way tighter than the size chart suggests, it runs at least one size small."]
DEFECT_TEXT = ["The seam split after the first wear.", "The zipper broke within a week.",
               "The strap came loose on the second use.", "The stitching started unraveling almost immediately."]
REVIEW_GOOD = ["Great quality for the price.", "Exactly as described and well made.",
               "Comfortable and looks great.", "Would buy again.", "Solid value, no complaints."]
REVIEW_MIXED = ["Decent, but not exceptional.", "It is fine for the price.", "Okay quality, shipping was slow."]
HIGHLY_RATED_TEXT = ["Still looks brand new after months of heavy use.",
                     "Easily the best quality item I have bought this year.",
                     "Held up perfectly through daily use; outstanding durability."]
CHAT_TOPICS = {
    "ORDER_STATUS": ["Customer asked where their online order was. Agent confirmed it shipped and shared tracking.",
                     "Customer reported a delivery delay. Agent apologized and confirmed a new delivery estimate."],
    "LOYALTY_POINTS": ["Customer asked why loyalty points were missing from a recent purchase. Agent added the points manually.",
                       "Customer asked how to redeem loyalty points. Agent explained points apply at checkout."],
    "RETURN_POLICY": ["Customer asked about the return window. Agent confirmed returns are accepted within 30 days.",
                      "Customer asked whether online orders can be returned in store. Agent confirmed they can."],
    "STORE_HOURS": ["Customer asked about holiday store hours. Agent shared the extended holiday schedule."],
}


# --------------------------------------------------------------------------- inputs
def load_inputs(project: str, location: str) -> dict[str, pd.DataFrame]:
    from google.cloud import bigquery
    client = bigquery.Client(project=project, location=location)
    cfg = bigquery.QueryJobConfig(maximum_bytes_billed=MAX_BYTES)
    q = lambda sql: client.query(sql, job_config=cfg).to_dataframe(create_bqstorage_client=False)  # noqa: E731
    return {
        "products": q(f"SELECT sku_id, product_name, department, category, brand, list_price "
                      f"FROM `{project}.c360_bronze.products`"),
        "returns": q(f"SELECT order_item_id, order_id, order_date, channel, master_customer_id, sku_id, return_reason "
                     f"FROM `{project}.c360_gold.fct_orders` "
                     f"WHERE order_type = 'ORDER_RETURN' AND master_customer_id IS NOT NULL"),
        "sales": q(f"SELECT order_item_id, order_id, order_date, channel, master_customer_id, sku_id, "
                   f"returned_qty_attributed FROM `{project}.c360_gold.fct_orders` "
                   f"WHERE order_type = 'SALE' AND master_customer_id IS NOT NULL"),
    }


# --------------------------------------------------------------------------- planting
def plant_facts(products: pd.DataFrame, returns: pd.DataFrame, sales: pd.DataFrame) -> dict[str, list[str]]:
    fit_skus = set(products.loc[products["department"].isin(["Apparel", "Footwear"]), "sku_id"])
    dnf = returns[(returns["return_reason"] == "DID_NOT_FIT") & returns["sku_id"].isin(fit_skus)]
    runs_small = dnf["sku_id"].value_counts().sort_index().sort_values(ascending=False, kind="stable")
    runs_small = list(runs_small[runs_small >= 2].index[:N_RUNS_SMALL])

    dmg = returns[(returns["return_reason"] == "DAMAGED") & ~returns["sku_id"].isin(runs_small)]
    defect = dmg["sku_id"].value_counts().sort_index().sort_values(ascending=False, kind="stable")
    defect = list(defect[defect >= 2].index[:N_DEFECT])

    returned_skus = set(returns["sku_id"])
    sold = sales[~sales["sku_id"].isin(returned_skus)]["sku_id"].value_counts().sort_index()
    highly = list(sold.sort_values(ascending=False, kind="stable").index[:N_HIGHLY_RATED])
    return {"RUNS_SMALL": runs_small, "QUALITY_DEFECT": defect, "HIGHLY_RATED": highly}


# --------------------------------------------------------------------------- catalog
def build_catalog(rng: np.random.Generator, products: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for p in products.sort_values("sku_id").itertuples(index=False):
        d = p.department
        material = rng.choice(MATERIALS[d])
        use = rng.choice(USE_CASES[d])
        season = rng.choice(SEASONS)
        care = rng.choice(CARE[d])
        fit = rng.choice(FIT[d]) if d in FIT else None
        desc = (f"{p.product_name} by {p.brand}. {p.category} in {material}, designed for {use}. "
                f"Season: {season}. Care: {care}."
                + (f" Fit: {fit}." if fit else ""))
        rows.append({"sku_id": p.sku_id, "product_name": p.product_name, "department": d,
                     "category": p.category, "brand": p.brand, "list_price": float(p.list_price),
                     "material": material, "fit": fit, "care": care, "use_case": use, "season": season,
                     "description": desc})
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------- interactions
def build_interactions(rng: np.random.Generator, catalog: pd.DataFrame, returns: pd.DataFrame,
                       sales: pd.DataFrame, facts: dict[str, list[str]]) -> tuple[pd.DataFrame, list[dict]]:
    name = catalog.set_index("sku_id")["product_name"]
    small, defect, highly = set(facts["RUNS_SMALL"]), set(facts["QUALITY_DEFECT"]), set(facts["HIGHLY_RATED"])
    evidence: dict[str, list[str]] = {s: [] for v in facts.values() for s in v}
    rows: list[dict] = []

    def add(kind, channel, r, text, rating=None, days=0, sku_fact=False):
        iid = f"INT-{len(rows) + 1:07d}"
        rows.append({"interaction_id": iid, "interaction_type": kind, "channel": channel,
                     "master_customer_id": r.master_customer_id, "sku_id": r.sku_id, "order_id": r.order_id,
                     "created_at": pd.Timestamp(r.order_date) + pd.Timedelta(days=days, hours=int(rng.integers(9, 20))),
                     "rating": rating, "interaction_text": text})
        if sku_fact:
            evidence[r.sku_id].append(iid)

    # 1. return narratives: every planted-SKU return first, then a random fill
    planted_ret = returns[returns["sku_id"].isin(small | defect)]
    other_ret = returns.drop(planted_ret.index).sample(frac=1.0, random_state=SEED)
    chosen = pd.concat([planted_ret, other_ret]).head(N_RETURN_NARRATIVES)
    for r in chosen.itertuples(index=False):
        base = str(rng.choice(RETURN_TEXT.get(r.return_reason, RETURN_TEXT["CHANGED_MIND"])))
        fact = False
        if r.sku_id in small and r.return_reason == "DID_NOT_FIT":
            base, fact = str(rng.choice(RUNS_SMALL_TEXT)), True
        elif r.sku_id in defect and r.return_reason == "DAMAGED":
            base, fact = str(rng.choice(DEFECT_TEXT)), True
        channel = "STORE" if r.channel == "POS_STORE" else "WEB"
        add("RETURN_NARRATIVE", channel, r, f"Return of {name[r.sku_id]} ({r.sku_id}). {base}", sku_fact=fact)

    # 2. reviews: planted SKUs get enough reviews to be findable, then a random fill
    kept = sales[sales["returned_qty_attributed"] == 0]
    planted_sales = kept[kept["sku_id"].isin(small | defect | highly)].groupby("sku_id").head(12)
    fill = kept.drop(planted_sales.index).sample(n=N_REVIEWS, random_state=SEED)
    for r in pd.concat([planted_sales, fill]).head(N_REVIEWS).itertuples(index=False):
        fact = False
        if r.sku_id in small and rng.random() < 0.7:
            text, rating, fact = str(rng.choice(RUNS_SMALL_TEXT)), int(rng.integers(2, 4)), True
        elif r.sku_id in defect and rng.random() < 0.6:
            text, rating, fact = str(rng.choice(DEFECT_TEXT)), int(rng.integers(1, 3)), True
        elif r.sku_id in highly:
            text, rating, fact = str(rng.choice(HIGHLY_RATED_TEXT)), 5, True
        elif rng.random() < 0.75:
            text, rating = str(rng.choice(REVIEW_GOOD)), int(rng.integers(4, 6))
        else:
            text, rating = str(rng.choice(REVIEW_MIXED)), 3
        add("PRODUCT_REVIEW", "WEB_REVIEW", r, f"Review of {name[r.sku_id]} ({r.sku_id}), {rating}/5. {text}",
            rating=rating, days=int(rng.integers(3, 21)), sku_fact=fact)

    # 3. support chats fill the remainder; sizing chats for runs-small SKUs carry the fact
    n_chats = N_INTERACTIONS - len(rows)
    pool = sales.sample(n=n_chats, random_state=SEED + 1)
    for r in pool.itertuples(index=False):
        if r.sku_id in small:
            add("SUPPORT_CHAT", "CHAT", r,
                f"Customer asked about sizing for {name[r.sku_id]} ({r.sku_id}). Agent noted it runs small "
                f"and recommended ordering one size up.", days=int(rng.integers(0, 3)), sku_fact=True)
            continue
        topic = str(rng.choice(list(CHAT_TOPICS)))
        add("SUPPORT_CHAT", "CHAT", r, f"[{topic}] {rng.choice(CHAT_TOPICS[topic])}", days=int(rng.integers(0, 10)))

    df = pd.DataFrame(rows)
    claims = {"RUNS_SMALL": "{n} ({s}) runs small; customers recommend sizing up.",
              "QUALITY_DEFECT": "{n} ({s}) has a recurring durability defect (seams, zippers or straps failing).",
              "HIGHLY_RATED": "{n} ({s}) is highly rated for durability and quality."}
    fact_rows = [{"fact_id": f"F-{i + 1:03d}", "fact_type": t, "sku_id": s, "product_name": name[s],
                  "claim": claims[t].format(n=name[s], s=s), "evidence_interaction_ids": evidence[s]}
                 for i, (t, s) in enumerate((t, s) for t, skus in facts.items() for s in skus)]
    return df, fact_rows


# --------------------------------------------------------------------------- output
def write_outputs(catalog: pd.DataFrame, inter: pd.DataFrame, fact_rows: list[dict], out_dir: Path,
                  truth_path: Path) -> list[Path]:
    import pyarrow as pa
    import pyarrow.parquet as pq
    ts = pa.timestamp("us", tz="UTC")
    schemas = {
        "product_catalog_rich": pa.schema([
            ("sku_id", pa.string()), ("product_name", pa.string()), ("department", pa.string()),
            ("category", pa.string()), ("brand", pa.string()), ("list_price", pa.float64()),
            ("material", pa.string()), ("fit", pa.string()), ("care", pa.string()),
            ("use_case", pa.string()), ("season", pa.string()), ("description", pa.string())]),
        "customer_interactions": pa.schema([
            ("interaction_id", pa.string()), ("interaction_type", pa.string()), ("channel", pa.string()),
            ("master_customer_id", pa.string()), ("sku_id", pa.string()), ("order_id", pa.string()),
            ("created_at", ts), ("rating", pa.int64()), ("interaction_text", pa.string())]),
    }
    inter = inter.copy()
    inter["created_at"] = pd.to_datetime(inter["created_at"], utc=True)
    inter["rating"] = inter["rating"].astype("Int64")
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, df in (("product_catalog_rich", catalog), ("customer_interactions", inter)):
        path = out_dir / f"{name}.parquet"
        pq.write_table(pa.Table.from_pandas(df, schema=schemas[name], preserve_index=False), path,
                       compression="snappy")
        paths.append(path)
    truth_path.parent.mkdir(parents=True, exist_ok=True)
    truth_path.write_text("".join(json.dumps(f) + "\n" for f in fact_rows))
    return paths


def build(inputs: dict[str, pd.DataFrame]) -> tuple[pd.DataFrame, pd.DataFrame, list[dict]]:
    rng = np.random.default_rng(SEED)
    facts = plant_facts(inputs["products"], inputs["returns"], inputs["sales"])
    catalog = build_catalog(rng, inputs["products"])
    inter, fact_rows = build_interactions(rng, catalog, inputs["returns"], inputs["sales"], facts)
    return catalog, inter, fact_rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", default=os.environ.get("GOOGLE_CLOUD_PROJECT"))
    ap.add_argument("--location", default="us-west1")
    ap.add_argument("--dt", default="2026-12-07")
    ap.add_argument("--bucket", required=True)
    ap.add_argument("--truth", default="data/_truth/corpus_facts.jsonl")
    a = ap.parse_args()
    if not a.project:
        sys.exit("Set GOOGLE_CLOUD_PROJECT or pass --project")

    catalog, inter, fact_rows = build(load_inputs(a.project, a.location))
    out = Path("data/landing/corpus") / f"dt={a.dt}"
    paths = write_outputs(catalog, inter, fact_rows, out, Path(a.truth))
    print(f"catalog {len(catalog):,} | interactions {len(inter):,} "
          f"{inter['interaction_type'].value_counts().to_dict()} | planted facts {len(fact_rows)}")
    dest = f"{a.bucket}/landing/corpus/dt={a.dt}/"
    subprocess.run(["gcloud", "storage", "cp", *map(str, paths), dest], check=True)
    print(f"Uploaded to {dest}; facts written to {a.truth}")


if __name__ == "__main__":
    main()
