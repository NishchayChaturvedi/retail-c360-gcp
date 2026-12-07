#!/usr/bin/env python3
"""Generate messy omnichannel retail data for the Customer 360 Phase 1 build.

Outputs four Parquet files to data/landing/dt=<dt>/ and uploads them to
gs://<bucket>/landing/dt=<dt>/ with `gcloud storage cp`:

  crm_customers.parquet  10,000 rows  duplicate profiles (shared loyalty_id, email or
                                      phone with formatting noise), guest checkouts
                                      with null loyalty_id, junk placeholder emails and
                                      phones, households sharing a phone
  products.parquet        1,000 rows  department / category / brand / cost / price
  orders.parquet         40,000 rows  POS_STORE + ECOMMERCE, ~8% ORDER_RETURN rows
                                      arriving 2 hours to 7 days after the sale,
                                      inconsistent channel labels
  order_items.parquet   100,000 rows  line discounts, order-level promos, return lines
                                      that reference the original line, and a small
                                      number of exact CDC resends of the same line

A ground-truth file mapping every CRM record to its real person is written locally
to data/_truth/ (never uploaded) for identity-resolution evaluation in a later phase.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from faker import Faker

SEED = 20261207

N_CUSTOMER_ROWS = 10_000
N_PRODUCTS = 1_000
N_ORDERS = 40_000
N_ORDER_ITEMS = 100_000
RETURN_SHARE = 0.08            # share of order rows that are ORDER_RETURN
RESEND_ITEM_ROWS = 400         # exact duplicate line resends (CDC replay)
N_STORES = 40

# Duplicate CRM records layered on top of one base record per real person
DUP_SAME_LOYALTY = 600         # second profile in another system, same loyalty_id
DUP_GUEST_EMAIL = 450          # guest checkout by a member, same email (messy)
DUP_GUEST_PHONE = 300          # guest checkout by a member, no email, same phone
DUP_GUEST_GUEST_EMAIL = 250    # repeat guest, same email
DUP_GUEST_GUEST_PHONE = 100    # repeat guest, no email, same phone
N_PERSONS = N_CUSTOMER_ROWS - (DUP_SAME_LOYALTY + DUP_GUEST_EMAIL + DUP_GUEST_PHONE
                               + DUP_GUEST_GUEST_EMAIL + DUP_GUEST_GUEST_PHONE)
MEMBER_SHARE = 0.65
HOUSEHOLD_SHARED_PHONES = 80   # pairs of distinct members sharing one phone
JUNK_EMAIL_RECORDS = 150
JUNK_PHONE_RECORDS = 100

SALES_START = datetime(2025, 1, 1, tzinfo=timezone.utc)
SALES_END = datetime(2026, 11, 30, tzinfo=timezone.utc)

JUNK_EMAILS = ["noemail@noemail.com", "none@none.com", "na@na.com", "test@test.com"]
JUNK_PHONES = ["0000000000", "5555555555", "1234567890", "9999999999"]
EMAIL_DOMAINS = ["gmail.com", "yahoo.com", "outlook.com", "icloud.com", "hotmail.com",
                 "aol.com", "comcast.net"]
CITIES = [  # (city, state, area code, zip prefix)
    ("San Jose", "CA", "408", "951"), ("Santa Clara", "CA", "408", "950"),
    ("Milpitas", "CA", "408", "950"), ("Fremont", "CA", "510", "945"),
    ("Oakland", "CA", "510", "946"), ("San Francisco", "CA", "415", "941"),
    ("Palo Alto", "CA", "650", "943"), ("Sunnyvale", "CA", "408", "940"),
    ("Sacramento", "CA", "916", "958"), ("Los Angeles", "CA", "213", "900"),
    ("San Diego", "CA", "619", "921"), ("Seattle", "WA", "206", "981"),
    ("Portland", "OR", "503", "972"), ("Phoenix", "AZ", "602", "850"),
    ("Las Vegas", "NV", "702", "891"), ("Denver", "CO", "303", "802"),
    ("Dallas", "TX", "214", "752"), ("Austin", "TX", "512", "787"),
    ("Chicago", "IL", "312", "606"), ("Atlanta", "GA", "404", "303"),
]
CATALOG = {  # department -> {category: (min_list_price, max_list_price)}
    "Apparel": {"Women's Tops": (12, 60), "Women's Dresses": (25, 120), "Men's Shirts": (15, 70),
                "Men's Pants": (20, 90), "Kids' Apparel": (8, 40), "Activewear": (15, 80)},
    "Footwear": {"Women's Shoes": (30, 140), "Men's Shoes": (35, 150), "Kids' Shoes": (20, 60)},
    "Home": {"Bedding": (25, 180), "Bath": (8, 60), "Kitchen": (10, 120), "Home Decor": (10, 90)},
    "Beauty": {"Skincare": (8, 70), "Fragrance": (25, 110), "Cosmetics": (6, 45)},
    "Accessories": {"Handbags": (25, 160), "Jewelry": (10, 90), "Watches": (30, 200)},
    "Toys": {"Toys & Games": (8, 70)},
}
BRANDS = ["Northpeak", "Coastline Co.", "Maple & Main", "Urban Thread", "Sierra Loom",
          "Brightwell", "Harbor Lane", "Juniper Home", "Kestrel", "Fable & Fern", "Ironbark",
          "Lumen Beauty", "Paloma", "Redwood Supply", "Solace", "Tidewater", "Verve Active",
          "Wren & Co.", "Zephyr Kids", "Atlas Leather"]
NICKNAMES = {"Robert": "Bob", "William": "Bill", "Elizabeth": "Liz", "Jennifer": "Jen",
             "Michael": "Mike", "Christopher": "Chris", "Katherine": "Kate", "Daniel": "Dan"}


# --------------------------------------------------------------------------- helpers
def make_phone(rng: np.random.Generator, area: str) -> str:
    """Valid NANP 10-digit number: exchange and line do not start with 0/1."""
    return f"{area}{rng.integers(2, 10)}{rng.integers(0, 100):02d}{rng.integers(0, 10000):04d}"


def fmt_phone(d10: str, rng: np.random.Generator) -> str:
    a, e, n = d10[:3], d10[3:6], d10[6:]
    return [f"({a}) {e}-{n}", f"{a}-{e}-{n}", f"{a}.{e}.{n}", f"+1 {a} {e} {n}",
            f"1{d10}", d10][rng.integers(0, 6)]


def mess_email(email: str, rng: np.random.Generator) -> str:
    r = rng.random()
    if r < 0.30:
        return email.upper()
    if r < 0.55:
        local, dom = email.split("@")
        return f"{local.capitalize()}@{dom.capitalize()}"
    if r < 0.75:
        return f"  {email} "
    return email


def mess_loyalty(lid: str, rng: np.random.Generator) -> str:
    r = rng.random()
    if r < 0.05:
        return lid.lower()
    if r < 0.08:
        return f"{lid} "
    return lid


def random_ts(rng: np.random.Generator, start: datetime, end: datetime, n: int) -> pd.Series:
    secs = rng.integers(0, int((end - start).total_seconds()), n)
    return pd.to_datetime(start) + pd.to_timedelta(secs, unit="s")


# --------------------------------------------------------------------------- products
def build_products(rng: np.random.Generator) -> pd.DataFrame:
    cats = [(d, c, lo, hi) for d, cs in CATALOG.items() for c, (lo, hi) in cs.items()]
    pick = rng.integers(0, len(cats), N_PRODUCTS)
    rows = []
    for i, k in enumerate(pick):
        dept, cat, lo, hi = cats[k]
        brand = BRANDS[rng.integers(0, len(BRANDS))]
        list_price = float(np.round(rng.uniform(lo, hi), 0) - 0.01)
        unit_cost = round(list_price * rng.uniform(0.38, 0.62), 2)
        rows.append({
            "sku_id": f"SKU-{100001 + i}",
            "product_name": f"{brand} {cat.split()[-1]} {rng.integers(100, 999)}",
            "department": dept,
            "category": cat,
            "brand": brand,
            "unit_cost": unit_cost,
            "list_price": list_price,
            "is_active": bool(rng.random() > 0.04),
        })
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------- customers
def build_customers(rng: np.random.Generator, fake: Faker) -> tuple[pd.DataFrame, pd.DataFrame]:
    persons = []
    used_emails: set[str] = set()
    for pid in range(N_PERSONS):
        first, last = fake.first_name(), fake.last_name()
        city, state, area, zip3 = CITIES[rng.integers(0, len(CITIES))]
        is_member = rng.random() < MEMBER_SHARE
        base = f"{first}.{last}".lower().replace("'", "").replace(" ", "")
        email = f"{base}{rng.integers(1, 999)}@{EMAIL_DOMAINS[rng.integers(0, len(EMAIL_DOMAINS))]}"
        while email in used_emails:
            email = f"{base}{rng.integers(1, 9999)}@{EMAIL_DOMAINS[rng.integers(0, len(EMAIL_DOMAINS))]}"
        used_emails.add(email)
        persons.append({
            "person_id": pid, "first": first, "last": last, "city": city, "state": state,
            "zip": f"{zip3}{rng.integers(0, 100):02d}", "street": fake.street_address(),
            "member": is_member,
            "loyalty_id": f"LY{rng.integers(10_000_000, 99_999_999)}" if is_member else None,
            "email": email if rng.random() < (0.97 if is_member else 0.85) else None,
            "phone": make_phone(rng, area) if rng.random() < (0.85 if is_member else 0.60) else None,
            "birth_date": fake.date_of_birth(minimum_age=18, maximum_age=85)
            if rng.random() < (0.70 if is_member else 0.10) else None,
        })
    # loyalty ids must be unique per member
    seen = set()
    for p in persons:
        while p["loyalty_id"] is not None and p["loyalty_id"] in seen:
            p["loyalty_id"] = f"LY{rng.integers(10_000_000, 99_999_999)}"
        if p["loyalty_id"]:
            seen.add(p["loyalty_id"])

    members = [p for p in persons if p["member"]]
    guests = [p for p in persons if not p["member"]]

    # Households: two distinct members share one phone (must NOT be merged)
    hh = rng.choice(len(members), HOUSEHOLD_SHARED_PHONES * 2, replace=False)
    for a, b in hh.reshape(-1, 2):
        if members[a]["phone"] is None:
            members[a]["phone"] = make_phone(rng, "408")
        members[b]["phone"] = members[a]["phone"]
        members[b]["last"] = members[a]["last"]

    records = []

    def add_record(p, *, source, loyalty, email, phone, first=None, last=None,
                   street=None, created=None):
        created = created or random_ts(rng, datetime(2019, 1, 1, tzinfo=timezone.utc),
                                       SALES_END, 1)[0]
        records.append({
            "person_id": p["person_id"],
            "source_system": source,
            "loyalty_id": loyalty,
            "first_name": first if first is not None else p["first"],
            "last_name": last if last is not None else p["last"],
            "email": email,
            "phone": phone,
            "address_line1": street or p["street"],
            "city": p["city"], "state": p["state"], "postal_code": p["zip"],
            "birth_date": p["birth_date"],
            "marketing_opt_in": bool(rng.random() < 0.55),
            "created_at": created,
            "updated_at": created + pd.Timedelta(days=int(rng.integers(0, 400))),
        })

    # 1. one base record per person
    for p in persons:
        src = (["LOYALTY_APP", "POS", "ECOM"][rng.integers(0, 3)] if p["member"]
               else ["ECOM", "POS"][rng.integers(0, 2)])
        add_record(p, source=src,
                   loyalty=mess_loyalty(p["loyalty_id"], rng) if p["loyalty_id"] else None,
                   email=p["email"],
                   phone=fmt_phone(p["phone"], rng) if p["phone"] else None)

    def pick(pool, n, need=None):
        cand = [p for p in pool if need is None or p[need] is not None]
        idx = rng.choice(len(cand), n, replace=False)
        return [cand[i] for i in idx]

    # 2. same member, second system profile, same loyalty_id, noisy contact data
    for p in pick(members, DUP_SAME_LOYALTY):
        first = NICKNAMES.get(p["first"], p["first"])
        add_record(p, source=["POS", "ECOM"][rng.integers(0, 2)],
                   loyalty=mess_loyalty(p["loyalty_id"], rng),
                   email=mess_email(p["email"], rng) if p["email"] and rng.random() < 0.8 else None,
                   phone=fmt_phone(p["phone"], rng) if p["phone"] and rng.random() < 0.7 else None,
                   first=first.upper() if rng.random() < 0.2 else first,
                   street=fake.street_address() if rng.random() < 0.25 else None)
    # 3. member checks out as guest with the same email
    for p in pick(members, DUP_GUEST_EMAIL, need="email"):
        add_record(p, source="ECOM", loyalty=None, email=mess_email(p["email"], rng),
                   phone=fmt_phone(p["phone"], rng) if p["phone"] and rng.random() < 0.5 else None)
    # 4. member checks out as guest with phone only (store e-receipt)
    for p in pick(members, DUP_GUEST_PHONE, need="phone"):
        add_record(p, source="POS", loyalty=None,
                   email=JUNK_EMAILS[rng.integers(0, len(JUNK_EMAILS))] if rng.random() < 0.3 else None,
                   phone=fmt_phone(p["phone"], rng))
    # 5. repeat guest, same email
    for p in pick(guests, DUP_GUEST_GUEST_EMAIL, need="email"):
        add_record(p, source=["ECOM", "POS"][rng.integers(0, 2)], loyalty=None,
                   email=mess_email(p["email"], rng),
                   phone=fmt_phone(p["phone"], rng) if p["phone"] and rng.random() < 0.4 else None)
    # 6. repeat guest, phone only
    for p in pick(guests, DUP_GUEST_GUEST_PHONE, need="phone"):
        add_record(p, source="POS", loyalty=None, email=None, phone=fmt_phone(p["phone"], rng))

    df = pd.DataFrame(records)

    # Junk placeholders on records whose person has no duplicates (they must stay unmerged)
    singles = df.groupby("person_id")["person_id"].transform("size").eq(1)
    single_idx = df.index[singles].to_numpy()
    junk_e = rng.choice(single_idx, JUNK_EMAIL_RECORDS, replace=False)
    df.loc[junk_e, "email"] = rng.choice(JUNK_EMAILS, JUNK_EMAIL_RECORDS)
    junk_p = rng.choice(np.setdiff1d(single_idx, junk_e), JUNK_PHONE_RECORDS, replace=False)
    df.loc[junk_p, "phone"] = [fmt_phone(x, rng) for x in rng.choice(JUNK_PHONES, JUNK_PHONE_RECORDS)]

    df = df.sample(frac=1.0, random_state=SEED).reset_index(drop=True)
    df.insert(0, "customer_id", [f"CRM-{i:07d}" for i in rng.permutation(N_CUSTOMER_ROWS) + 1])
    df["is_guest"] = df["loyalty_id"].isna()
    df["created_at"] = pd.to_datetime(df["created_at"], utc=True).dt.floor("s")
    df["updated_at"] = pd.to_datetime(df["updated_at"], utc=True).dt.floor("s")

    truth = df[["customer_id", "person_id"]].copy()
    crm = df.drop(columns=["person_id"])
    return crm, truth


# --------------------------------------------------------------------------- orders
def _sale_timestamps(rng: np.random.Generator, channels: np.ndarray) -> pd.Series:
    days = pd.date_range(SALES_START, SALES_END, freq="D")
    w = np.ones(len(days))
    w[days.month.isin([11, 12])] *= 1.6
    w[days.dayofweek >= 5] *= 1.25
    w /= w.sum()
    day = days[rng.choice(len(days), len(channels), p=w)]
    # store hours 9-21 local (~17-05 UTC), web orders round the clock
    store_h = rng.integers(17, 29, len(channels)) % 24
    web_h = rng.integers(0, 24, len(channels))
    hour = np.where(channels == "POS_STORE", store_h, web_h)
    secs = hour * 3600 + rng.integers(0, 3600, len(channels))
    return pd.Series(day + pd.to_timedelta(secs, unit="s"))


def messy_channel(ch: str, rng: np.random.Generator) -> str:
    r = rng.random()
    if r < 0.90:
        return ch
    variants = {"POS_STORE": ["pos_store", " POS_STORE", "POS", "Store"],
                "ECOMMERCE": ["ecommerce", "ECOMMERCE ", "ECOM", "Web"]}[ch]
    return variants[rng.integers(0, len(variants))]


def build_orders(rng: np.random.Generator, crm: pd.DataFrame, truth: pd.DataFrame,
                 products: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    n_ret = int(round(N_ORDERS * RETURN_SHARE))
    n_sale = N_ORDERS - n_ret
    n_unique_items = N_ORDER_ITEMS - RESEND_ITEM_ROWS

    # --- who buys: person-level activity and channel lean
    recs = crm.merge(truth, on="customer_id")
    person_ids = recs["person_id"].unique()
    is_member = recs.groupby("person_id")["loyalty_id"].apply(lambda s: s.notna().any())
    member_arr = is_member.reindex(person_ids).to_numpy()
    activity = rng.lognormal(mean=np.where(member_arr, 1.0, 0.0), sigma=0.9)
    lean = rng.choice([0.9, 0.15, 0.5], len(person_ids), p=[0.45, 0.30, 0.25])  # P(store)
    by_person = recs.groupby("person_id")["customer_id"].apply(list).to_dict()
    src_by_cust = dict(zip(recs["customer_id"], recs["source_system"]))

    buyer = rng.choice(len(person_ids), n_sale, p=activity / activity.sum())
    channel = np.where(rng.random(n_sale) < lean[buyer], "POS_STORE", "ECOMMERCE")

    cust_ids = []
    for b, ch in zip(buyer, channel):
        cands = by_person[person_ids[b]]
        if len(cands) > 1:
            pref = [c for c in cands if src_by_cust[c] == ("POS" if ch == "POS_STORE" else "ECOM")]
            cands = pref if pref and rng.random() < 0.7 else cands
        cust_ids.append(cands[rng.integers(0, len(cands))])
    cust_ids = np.array(cust_ids, dtype=object)
    anon = (channel == "POS_STORE") & (rng.random(n_sale) < 0.06)   # unidentified POS sales
    cust_ids[anon] = None

    sale_ts = _sale_timestamps(rng, channel)
    sale_ids = np.array([f"SO-{i:08d}" for i in rng.permutation(n_sale) + 10_000_000])
    store_ids = np.array([f"ST-{rng.integers(1, N_STORES + 1):03d}" for _ in range(n_sale)],
                         dtype=object)
    store_ids[channel == "ECOMMERCE"] = None
    promo = np.where((channel == "ECOMMERCE") & (rng.random(n_sale) < 0.20),
                     rng.choice(["WELCOME15", "HOLIDAY15", "FLASH15"], n_sale), None)

    # --- line counts per sale order, then pick returned orders
    counts = 1 + np.minimum(rng.poisson(1.6, n_sale), 11)
    ret_w = np.where(channel == "ECOMMERCE", 2.0, 1.0)
    ret_orig = rng.choice(n_sale, n_ret, replace=False, p=ret_w / ret_w.sum())
    ret_lines = np.minimum(rng.choice([1, 1, 1, 2], n_ret), counts[ret_orig])
    min_count = np.ones(n_sale, dtype=int)
    min_count[ret_orig] = ret_lines
    diff = (n_unique_items - ret_lines.sum()) - counts.sum()
    while diff != 0:  # nudge line counts so totals land exactly on target
        i = rng.integers(0, n_sale)
        if diff > 0 and counts[i] < 12:
            counts[i] += 1
            diff -= 1
        elif diff < 0 and counts[i] > min_count[i]:
            counts[i] -= 1
            diff += 1

    # --- sale lines
    pop = rng.zipf(1.6, N_PRODUCTS).astype(float)
    pop = np.minimum(pop, 200) / np.minimum(pop, 200).sum()
    skus = products["sku_id"].to_numpy()
    list_px = products["list_price"].to_numpy()
    n_lines = counts.sum()
    sku_idx = rng.choice(N_PRODUCTS, n_lines, p=pop)
    qty = rng.choice([1, 2, 3], n_lines, p=[0.81, 0.15, 0.04])
    line_disc = np.where(rng.random(n_lines) < 0.30,
                         rng.choice([0.10, 0.15, 0.20, 0.25, 0.30, 0.40], n_lines), 0.0)
    order_of_line = np.repeat(np.arange(n_sale), counts)
    order_disc = np.where(pd.notna(promo[order_of_line]), 0.15, 0.0)
    eff_disc = 1 - (1 - line_disc) * (1 - order_disc)
    unit_list = list_px[sku_idx]
    unit_sale = np.round(unit_list * (1 - eff_disc), 2)
    line_no = np.concatenate([np.arange(1, c + 1) for c in counts])

    sale_items = pd.DataFrame({
        "order_id": sale_ids[order_of_line],
        "line_number": line_no,
        "sku_id": skus[sku_idx],
        "quantity": qty,
        "unit_list_price": unit_list,
        "unit_sale_price": unit_sale,
        "discount_amount": np.round((unit_list - unit_sale) * qty, 2),
        "extended_amount": np.round(unit_sale * qty, 2),
        "returned_order_item_id": None,
        "return_reason": None,
    })
    sale_items["order_item_id"] = [f"OI-{i:09d}" for i in range(1, len(sale_items) + 1)]
    line_start = np.concatenate([[0], np.cumsum(counts)[:-1]])

    # --- return orders and return lines
    ret_delay = pd.to_timedelta(rng.integers(2 * 3600, 7 * 86400, n_ret), unit="s")
    ret_ts = sale_ts.iloc[ret_orig].reset_index(drop=True) + ret_delay
    orig_ch = channel[ret_orig]
    ret_ch = np.where((orig_ch == "ECOMMERCE") & (rng.random(n_ret) < 0.35), "POS_STORE", orig_ch)
    any_store = np.array([f"ST-{rng.integers(1, N_STORES + 1):03d}" for _ in range(n_ret)],
                         dtype=object)
    ret_store = np.where(orig_ch == "POS_STORE", store_ids[ret_orig], any_store)
    ret_store = np.where(ret_ch == "POS_STORE", ret_store, None).astype(object)
    ret_ids = np.array([f"RO-{i:08d}" for i in rng.permutation(n_ret) + 10_000_000])
    reasons = ["DID_NOT_FIT", "DAMAGED", "CHANGED_MIND", "NOT_AS_DESCRIBED", "LATE_DELIVERY"]

    ret_rows = []
    next_id = len(sale_items) + 1
    for k, (o, nl) in enumerate(zip(ret_orig, ret_lines)):
        picks = rng.choice(counts[o], nl, replace=False)
        for ln, li in enumerate(sorted(picks), start=1):
            src = sale_items.iloc[line_start[o] + li]
            rq = int(rng.integers(1, src["quantity"] + 1))
            ret_rows.append({
                "order_id": ret_ids[k], "line_number": ln, "sku_id": src["sku_id"],
                "quantity": rq,  # positive; sign comes from order_type downstream
                "unit_list_price": src["unit_list_price"],
                "unit_sale_price": src["unit_sale_price"],
                "discount_amount": round((src["unit_list_price"] - src["unit_sale_price"]) * rq, 2),
                "extended_amount": round(src["unit_sale_price"] * rq, 2),
                "returned_order_item_id": src["order_item_id"],
                "return_reason": reasons[rng.integers(0, len(reasons))],
                "order_item_id": f"OI-{next_id:09d}",
            })
            next_id += 1
    items = pd.concat([sale_items, pd.DataFrame(ret_rows)], ignore_index=True)

    # --- order headers
    pay_pos = ["CARD", "CARD", "CASH", "MOBILE_WALLET"]
    pay_web = ["CARD", "CARD", "PAYPAL", "GIFT_CARD"]
    sales = pd.DataFrame({
        "order_id": sale_ids, "order_type": "SALE", "original_order_id": None,
        "customer_id": cust_ids,
        "channel": [messy_channel(c, rng) for c in channel],
        "store_id": store_ids, "order_ts": sale_ts.to_numpy(),
        "payment_method": [(pay_pos if c == "POS_STORE" else pay_web)[rng.integers(0, 4)] for c in channel],
        "promo_code": promo,
    })
    rets = pd.DataFrame({
        "order_id": ret_ids, "order_type": "ORDER_RETURN", "original_order_id": sale_ids[ret_orig],
        "customer_id": cust_ids[ret_orig],
        "channel": [messy_channel(c, rng) for c in ret_ch],
        "store_id": ret_store, "order_ts": ret_ts.to_numpy(),
        "payment_method": "REFUND_TO_ORIGINAL", "promo_code": None,
    })
    orders = pd.concat([sales, rets], ignore_index=True)
    orders["order_ts"] = pd.to_datetime(orders["order_ts"], utc=True).dt.floor("s")
    orders["order_status"] = "COMPLETED"
    orders["source_updated_at"] = orders["order_ts"] + pd.to_timedelta(
        rng.integers(60, 3600, len(orders)), unit="s")
    orders = orders.sample(frac=1.0, random_state=SEED).reset_index(drop=True)

    # --- extraction timestamps and CDC resends
    ts_by_order = dict(zip(orders["order_id"], orders["order_ts"]))
    items["source_extracted_at"] = items["order_id"].map(ts_by_order) + pd.to_timedelta(
        rng.integers(600, 86400, len(items)), unit="s")
    resend = items.sample(n=RESEND_ITEM_ROWS, random_state=SEED).copy()
    resend["source_extracted_at"] = resend["source_extracted_at"] + pd.Timedelta(days=1)
    items = pd.concat([items, resend], ignore_index=True)
    items = items.sample(frac=1.0, random_state=SEED + 1).reset_index(drop=True)
    items = items[["order_item_id", "order_id", "line_number", "sku_id", "quantity",
                   "unit_list_price", "unit_sale_price", "discount_amount", "extended_amount",
                   "returned_order_item_id", "return_reason", "source_extracted_at"]]
    orders = orders[["order_id", "order_type", "original_order_id", "customer_id", "channel",
                     "store_id", "order_ts", "order_status", "payment_method", "promo_code",
                     "source_updated_at"]]
    return orders, items


# --------------------------------------------------------------------------- output
TS = pa.timestamp("us", tz="UTC")
SCHEMAS = {
    "crm_customers": pa.schema([
        ("customer_id", pa.string()), ("source_system", pa.string()), ("loyalty_id", pa.string()),
        ("first_name", pa.string()), ("last_name", pa.string()), ("email", pa.string()),
        ("phone", pa.string()), ("address_line1", pa.string()), ("city", pa.string()),
        ("state", pa.string()), ("postal_code", pa.string()), ("birth_date", pa.date32()),
        ("marketing_opt_in", pa.bool_()), ("created_at", TS), ("updated_at", TS),
        ("is_guest", pa.bool_())]),
    "products": pa.schema([
        ("sku_id", pa.string()), ("product_name", pa.string()), ("department", pa.string()),
        ("category", pa.string()), ("brand", pa.string()), ("unit_cost", pa.float64()),
        ("list_price", pa.float64()), ("is_active", pa.bool_())]),
    "orders": pa.schema([
        ("order_id", pa.string()), ("order_type", pa.string()), ("original_order_id", pa.string()),
        ("customer_id", pa.string()), ("channel", pa.string()), ("store_id", pa.string()),
        ("order_ts", TS), ("order_status", pa.string()), ("payment_method", pa.string()),
        ("promo_code", pa.string()), ("source_updated_at", TS)]),
    "order_items": pa.schema([
        ("order_item_id", pa.string()), ("order_id", pa.string()), ("line_number", pa.int64()),
        ("sku_id", pa.string()), ("quantity", pa.int64()), ("unit_list_price", pa.float64()),
        ("unit_sale_price", pa.float64()), ("discount_amount", pa.float64()),
        ("extended_amount", pa.float64()), ("returned_order_item_id", pa.string()),
        ("return_reason", pa.string()), ("source_extracted_at", TS)]),
}


def write_parquet(df: pd.DataFrame, name: str, out_dir: Path) -> Path:
    path = out_dir / f"{name}.parquet"
    table = pa.Table.from_pandas(df, schema=SCHEMAS[name], preserve_index=False)
    pq.write_table(table, path, compression="snappy")
    return path


def build_all(seed: int = SEED) -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(seed)
    fake = Faker("en_US")
    Faker.seed(seed)
    products = build_products(rng)
    crm, truth = build_customers(rng, fake)
    orders, items = build_orders(rng, crm, truth, products)
    crm["birth_date"] = pd.to_datetime(crm["birth_date"]).dt.date
    return {"crm_customers": crm, "products": products, "orders": orders,
            "order_items": items, "_truth": truth}


def profile(d: dict[str, pd.DataFrame]) -> None:
    crm, orders, items = d["crm_customers"], d["orders"], d["order_items"]
    print("\nGenerated data profile")
    for k in ("crm_customers", "products", "orders", "order_items"):
        print(f"  {k:<15}{len(d[k]):>9,} rows")
    print(f"  guest CRM records (null loyalty_id): {crm['loyalty_id'].isna().mean():.1%}")
    print(f"  real persons behind CRM records:     {d['_truth']['person_id'].nunique():,}")
    print(f"  ORDER_RETURN share of order rows:    {(orders['order_type'] == 'ORDER_RETURN').mean():.1%}")
    print(f"  anonymous orders (null customer_id): {orders['customer_id'].isna().mean():.1%}")
    print(f"  distinct order_item_id:              {items['order_item_id'].nunique():,}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dt", default="2026-12-07", help="landing partition date")
    ap.add_argument("--bucket", default=None,
                    help="gs:// bucket; defaults to gs://$GOOGLE_CLOUD_PROJECT-retail-c360-raw")
    ap.add_argument("--out-dir", default="data/landing")
    ap.add_argument("--no-upload", action="store_true")
    args = ap.parse_args()

    data = build_all()
    out = Path(args.out_dir) / f"dt={args.dt}"
    out.mkdir(parents=True, exist_ok=True)
    files = [write_parquet(data[k], k, out)
             for k in ("crm_customers", "products", "orders", "order_items")]
    truth_dir = Path("data/_truth")
    truth_dir.mkdir(parents=True, exist_ok=True)
    data["_truth"].to_csv(truth_dir / "crm_person_truth.csv", index=False)
    profile(data)

    if args.no_upload:
        print(f"\nWrote {len(files)} files to {out} (upload skipped)")
        return
    project = os.environ.get("GOOGLE_CLOUD_PROJECT")
    bucket = args.bucket or (f"gs://{project}-retail-c360-raw" if project else None)
    if not bucket:
        sys.exit("Set GOOGLE_CLOUD_PROJECT or pass --bucket")
    dest = f"{bucket}/landing/dt={args.dt}/"
    subprocess.run(["gcloud", "storage", "cp", *map(str, files), dest], check=True)
    print(f"\nUploaded {len(files)} files to {dest}")


if __name__ == "__main__":
    main()
