"""Build database/seeds/demo_product_catalog.sql from the Amazon Reviews 2023 metadata files.

    uv run --locked python -m scripts.build_demo_catalog [--fashion 12000] [--seed 7]

The metadata files are 5-20 GB each, so this reads random 256 KB slices with HTTP range requests
instead of downloading them. Each slice holds whole JSON lines; the partial lines at both ends are
discarded. Fashion products (meta_Clothing_Shoes_and_Jewelry) keep Amazon's leaf category as their
category. Other files map to the fixed non-fashion categories. Prices are converted from USD to VND
at 25,000 and rounded to 1,000 VND, like the previous seed.
"""

import argparse
import json
import random
import re
import threading
import unicodedata
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

BASE = "https://huggingface.co/datasets/McAuley-Lab/Amazon-Reviews-2023/resolve/main/raw/meta_categories/"
OUT = Path(__file__).resolve().parents[1] / "database" / "seeds" / "demo_product_catalog.sql"
SLICE = 256 * 1024
USD_TO_VND = 25_000
QUANTITY = 25
MIN_LEAF = 15
MAX_LEAF_SHARE = 0.05
DEPARTMENTS = {"Women", "Men", "Girls", "Boys", "Baby"}

SHOPS = {  # slug: (name, province code, category name)
    "thoi-trang": ("Demo Fashion Shop", "79", "Fashion"),
    "dien-tu": ("Demo Electronics Shop", "01", "Electronics"),
    "nha-cua-va-doi-song": ("Demo Home & Living Shop", "48", "Home & Living"),
    "sach-va-van-phong-pham": ("Demo Bookshop", "01", "Books & Stationery"),
}
# category slug: (name, shop slug, source file, target count)
FIXED = {
    "dien-thoai-va-phu-kien": ("Phones & Accessories", "dien-tu", "Cell_Phones_and_Accessories", 1000),
    "thiet-bi-am-thanh": ("Audio Equipment", "dien-tu", "Electronics", 800),
    "may-tinh-va-phu-kien": ("Computers & Accessories", "dien-tu", "Electronics", 1000),
    "do-dung-nha-bep": ("Kitchenware", "nha-cua-va-doi-song", "Home_and_Kitchen", 1000),
    "trang-tri-nha-cua": ("Home Décor", "nha-cua-va-doi-song", "Home_and_Kitchen", 800),
    "do-gia-dung": ("Household Goods", "nha-cua-va-doi-song", "Home_and_Kitchen", 1000),
    "sach": ("Books", "sach-va-van-phong-pham", "Books", 1000),
    "dung-cu-hoc-tap": ("School Supplies", "sach-va-van-phong-pham", "Office_Products", 700),
    "van-phong-pham": ("Stationery", "sach-va-van-phong-pham", "Office_Products", 700),
}


def fixed_category(file: str, path: list[str]) -> str | None:
    text = " > ".join(path).lower()
    if file == "Cell_Phones_and_Accessories":
        return "dien-thoai-va-phu-kien"
    if file == "Electronics":
        if any(word in text for word in ("headphone", "speaker", "home audio", "portable audio")):
            return "thiet-bi-am-thanh"
        return "may-tinh-va-phu-kien" if "computers" in text else None
    if file == "Home_and_Kitchen":
        if "kitchen & dining" in text:
            return "do-dung-nha-bep"
        return "trang-tri-nha-cua" if "home décor" in text or "home decor" in text else "do-gia-dung"
    if file == "Books":
        return "sach"
    if file == "Office_Products":
        return "dung-cu-hoc-tap" if "school" in text else "van-phong-pham"
    return None


def slugify(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:90]


def clean(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text)).strip()


def convert(line: str) -> dict | None:
    try:
        item = json.loads(line)
    except json.JSONDecodeError:
        return None
    title = clean(item.get("title") or "")
    price = item.get("price")
    try:
        price = float(price)
    except (TypeError, ValueError):
        return None
    images = []
    for image in item.get("images") or []:
        url = image.get("large") or image.get("hi_res")
        if url and url not in images:
            images.append(url)
    path = [part for part in (item.get("categories") or []) if part]
    if not (item.get("parent_asin") and title and price > 0 and images and "�" not in title):
        return None
    text = [clean(part) for part in (item.get("features") or []) + (item.get("description") or [])]
    description = "\n".join(part for part in text if part)[:900] or title
    store = clean(item.get("store") or "")[:100]
    vnd = max(1000, round(price * USD_TO_VND / 1000) * 1000)
    return {"source": "amazon-reviews-2023", "source_id": item["parent_asin"], "name": title[:300],
            "brand": store or None, "description": description, "price": vnd, "images": images[:4], "path": path}


class Source:
    """One metadata file read through random range requests."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.url = f"{BASE}meta_{name}.jsonl"
        self.client = httpx.Client(timeout=60, follow_redirects=True)
        probe = self.client.get(self.url, headers={"Range": "bytes=0-0"})
        probe.raise_for_status()
        self.size = int(probe.headers["Content-Range"].rsplit("/", 1)[1])
        self.url = str(probe.url)  # the signed CDN address; valid long enough for one run

    def slice(self, rng: random.Random) -> list[dict]:
        start = rng.randrange(0, self.size - SLICE)
        response = self.client.get(self.url, headers={"Range": f"bytes={start}-{start + SLICE - 1}"})
        response.raise_for_status()
        lines = response.content.decode("utf-8", "replace").split("\n")[1:-1]
        return [item for item in map(convert, lines) if item]


def sample(name: str, wanted, rng: random.Random, limit: int) -> dict[str, dict]:
    """Draw random slices until wanted(items) says enough, or `limit` slices were read."""
    source = Source(name)
    found: dict[str, dict] = {}
    seeds = [rng.random() for _ in range(limit)]
    lock = threading.Lock()
    done = threading.Event()

    def read(seed: float) -> None:
        if done.is_set():
            return
        try:
            items = source.slice(random.Random(seed))
        except httpx.HTTPError:
            return
        with lock:
            for item in items:
                found.setdefault(item["source_id"], item)
            if wanted(found):
                done.set()

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(read, seeds))
    print(f"{name}: {len(found)} usable products from random slices of a {source.size / 1e9:.1f} GB file")
    return found


def build_fashion(target: int, rng: random.Random) -> tuple[list[dict], dict[str, dict]]:
    def enough(found: dict[str, dict]) -> bool:
        return sum(1 for item in found.values() if item["path"][1:2] and item["path"][1] in DEPARTMENTS) >= target * 1.4

    found = sample("Clothing_Shoes_and_Jewelry", enough, rng, 4000)
    items = [item for item in found.values() if len(item["path"]) >= 3 and item["path"][1] in DEPARTMENTS]
    # Fold rare leaf categories into their parent until every category has enough products.
    for item in items:
        item["node"] = tuple(item["path"][1:])
    while True:
        counts = Counter(item["node"] for item in items)
        small = {node for node, count in counts.items() if count < MIN_LEAF and len(node) > 2}
        if not small:
            break
        for item in items:
            if item["node"] in small:
                item["node"] = item["node"][:-1]
    rng.shuffle(items)
    cap = int(target * MAX_LEAF_SHARE)
    taken: Counter = Counter()
    chosen = []
    for item in items:
        if taken[item["node"]] < cap and len(chosen) < target:
            taken[item["node"]] += 1
            chosen.append(item)
    names: Counter = Counter(node[-1] for node in taken)
    categories: dict[str, dict] = {}
    for node in sorted(taken):
        name = node[-1] if names[node[-1]] == 1 else f"{node[-1]} ({node[0]})"
        base = f"thoi-trang-{slugify(f'{node[0]} {node[-1]}')}"
        slug, suffix = base, 2
        while slug in categories:
            slug, suffix = f"{base}-{suffix}", suffix + 1
        categories[slug] = {"name": name, "shop": "thoi-trang", "node": node}
    by_node = {category["node"]: slug for slug, category in categories.items()}
    for item in chosen:
        item["category"] = by_node[item["node"]]
    return chosen, categories


def build_fixed(rng: random.Random) -> list[dict]:
    chosen = []
    for file in sorted({entry[2] for entry in FIXED.values()}):
        targets = {slug: entry[3] for slug, entry in FIXED.items() if entry[2] == file}
        found = sample(file, lambda f, t=targets, n=file: all(
            sum(1 for item in f.values() if fixed_category(n, item["path"]) == slug) >= want * 1.3
            for slug, want in t.items()), rng, 6000)
        buckets: dict[str, list[dict]] = {slug: [] for slug in targets}
        for item in found.values():
            slug = fixed_category(file, item["path"])
            if slug in buckets:
                buckets[slug].append(item)
        for slug, items in buckets.items():
            rng.shuffle(items)
            for item in items[:targets[slug]]:
                item["category"] = slug
                chosen.append(item)
            print(f"  {slug}: {min(len(items), targets[slug])}/{targets[slug]}")
    return chosen


def sql_text(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def write_seed(products: list[dict], fashion_categories: dict[str, dict]) -> None:
    lines = ["-- Demo catalog generated by scripts/build_demo_catalog.py. Apply migrations/001_catalog.sql first.",
             "-- Catalog source: https://huggingface.co/datasets/McAuley-Lab/Amazon-Reviews-2023",
             f"-- {len(products):,} products sampled from the metadata files. Fashion uses Amazon leaf categories.",
             f"-- Prices are USD converted at {USD_TO_VND:,} VND and rounded to 1,000 VND. Demo stock starts at {QUANTITY}.",
             "", "BEGIN;", "", "LOCK TABLE products IN SHARE ROW EXCLUSIVE MODE;", ""]
    shop_rows = ",\n    ".join(
        f"({sql_text(slug)}, {sql_text(name)}, {sql_text(province)}, {sql_text(category)})"
        for slug, (name, province, category) in SHOPS.items())
    lines += [f"""CREATE TEMP TABLE demo_shops (slug, name, province_code, category_name) ON COMMIT DROP AS
SELECT * FROM (VALUES
    {shop_rows}
) AS shop(slug, name, province_code, category_name);""", "",
              """INSERT INTO users (email, full_name, role)
SELECT 'demo.catalog.' || slug || '@example.invalid', name, 'seller' FROM demo_shops
ON CONFLICT (email) DO NOTHING;""", "",
              """INSERT INTO shops (slug, name, province_code)
SELECT 'demo-' || slug, name, province_code FROM demo_shops
ON CONFLICT (slug) DO NOTHING;""", "",
              """INSERT INTO shop_members (shop_id, user_id)
SELECT shops.id, users.id FROM demo_shops AS demo
JOIN shops ON shops.slug = 'demo-' || demo.slug
JOIN users ON users.email = 'demo.catalog.' || demo.slug || '@example.invalid'
ON CONFLICT (shop_id, user_id) DO NOTHING;""", "",
              "INSERT INTO categories (slug, name) SELECT slug, category_name FROM demo_shops ON CONFLICT (slug) DO NOTHING;",
              ""]
    child_rows = [(slug, name, shop) for slug, (name, shop, _, _) in FIXED.items()]
    child_rows += [(slug, entry["name"], entry["shop"]) for slug, entry in fashion_categories.items()]
    values = ",\n    ".join(f"({sql_text(s)}, {sql_text(n)}, {sql_text(p)})" for s, n, p in child_rows)
    lines += [f"""INSERT INTO categories (slug, name, parent_id)
SELECT child.slug, child.name, parent.id
FROM (VALUES
    {values}
) AS child(slug, name, parent_slug)
JOIN categories AS parent ON parent.slug = child.parent_slug
ON CONFLICT (slug) DO NOTHING;""", ""]

    shop_of = {slug: shop for slug, (_, shop, _, _) in FIXED.items()}
    shop_of.update({slug: "thoi-trang" for slug in fashion_categories})
    for start in range(0, len(products), 500):
        batch = [{"source": p["source"], "source_id": p["source_id"], "category_slug": p["category"],
                  "shop_slug": "demo-" + shop_of[p["category"]], "name": p["name"], "brand": p["brand"],
                  "description": p["description"], "price": p["price"], "images": p["images"]}
                 for p in products[start:start + 500]]
        payload = json.dumps(batch, ensure_ascii=False, separators=(",", ":"))
        assert "$amazon$" not in payload
        lines.append(f"""WITH seed AS (
    SELECT shops.id AS shop_id, categories.id AS category_id, item.*
    FROM jsonb_to_recordset($amazon${payload}$amazon$::jsonb) AS item(
        source text, source_id text, category_slug text, shop_slug text, name text, brand text,
        description text, price bigint, images text[])
    JOIN shops ON shops.slug = item.shop_slug
    JOIN categories ON categories.slug = item.category_slug
), new_products AS (
    INSERT INTO products (shop_id, category_id, name, brand, description, unit_price, status, source, source_product_id)
    SELECT shop_id, category_id, name, brand, description, price, 'active', source, source_id FROM seed
    ORDER BY source_id
    ON CONFLICT (shop_id, source, source_product_id) DO NOTHING
    RETURNING id, source_product_id
), new_inventory AS (
    INSERT INTO inventories (product_id, quantity)
    SELECT id, {QUANTITY} FROM new_products RETURNING product_id
)
INSERT INTO product_images (product_id, url, position)
SELECT product.id, image.url, image.ordinality - 1
FROM new_products AS product
JOIN seed ON seed.source_id = product.source_product_id
CROSS JOIN LATERAL unnest(seed.images) WITH ORDINALITY AS image(url, ordinality);
""")
    lines += ["COMMIT;", ""]
    OUT.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    print(f"Wrote {OUT} ({OUT.stat().st_size / 1e6:.1f} MB, {len(products):,} products)")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--fashion", type=int, default=12_000)
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args()
    rng = random.Random(args.seed)
    fashion, categories = build_fashion(args.fashion, rng)
    print(f"fashion: {len(fashion)} products in {len(categories)} leaf categories")
    others = build_fixed(rng)
    write_seed(fashion + others, categories)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
