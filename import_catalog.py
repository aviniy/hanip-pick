"""Build the SQLite and browser catalogs from Daegu Food and delivery snapshots."""
import argparse
import csv
from datetime import datetime, timezone
import html
import json
from pathlib import Path
import re
import sqlite3
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from recommend_combinations import combinations_by_menu

ROOT = Path(__file__).resolve().parent
SOURCE = "https://www.daegufood.go.kr/kor/api/tasty.html"
REFERENCE = "https://www.data.go.kr/data/15057236/openapi.do"
DISTRICT = "중구"
DEFAULT_MINIMUM_WON = 10_000
REGIONS = ("서울", "부산", "대구", "인천", "광주", "대전", "울산", "세종", "경기",
           "강원", "충북", "충남", "전북", "전남", "경북", "경남", "제주")
REGION_ALIASES = {
    "충청북": "충북", "충청남": "충남", "전라북": "전북", "전라남": "전남",
    "경상북": "경북", "경상남": "경남",
}
# 든해 uses a lot number in Daegu Food and a road address in Coupang Eats.
DAEGU_STORE_LINKS = {"1588": "coupangeats-701858"}
MENU_BREAK = re.compile(r"<br\s*/?\s*>", re.IGNORECASE)
PRICE = re.compile(
    r"\s+(?P<first>[0-9][0-9,]*)\s*(?:원\s*)?(?:[~～–-]\s*(?P<last>[0-9][0-9,]*)\s*)?원$"
)
SCHEMA = """
CREATE TABLE categories (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE
);
CREATE TABLE stores (
    id TEXT PRIMARY KEY,
    category_id INTEGER NOT NULL REFERENCES categories(id),
    name TEXT NOT NULL,
    address TEXT NOT NULL,
    region TEXT NOT NULL,
    hours TEXT,
    telephone TEXT,
    minimum_order_won INTEGER CHECK (minimum_order_won > 0),
    source_position INTEGER NOT NULL
);
CREATE TABLE menus (
    store_id TEXT NOT NULL REFERENCES stores(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    label TEXT NOT NULL,
    price_text TEXT,
    lowest_won INTEGER CHECK (lowest_won > 0),
    PRIMARY KEY (store_id, position)
) WITHOUT ROWID;
CREATE TABLE delivery_sources (
    store_id TEXT PRIMARY KEY REFERENCES stores(id) ON DELETE CASCADE,
    channel TEXT NOT NULL,
    menu_url TEXT NOT NULL,
    minimum_url TEXT,
    checked_at TEXT NOT NULL,
    search_area TEXT
);
CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


def parse_menu(value):
    lines = MENU_BREAK.sub("\n", html.unescape(value or "")).splitlines()
    for line in lines:
        line = " ".join(line.split())
        if not line:
            continue
        match = PRICE.search(line)
        if not match:
            yield line, None, None
            continue
        amount = int(match["first"].replace(",", ""))
        yield line[:match.start()].strip(), match[0].strip(), amount or None


def region_of(address, search_area=""):
    for value in (address, search_area):
        value = value.strip()
        if value.startswith(REGIONS):
            return value[:2]
        if value[:3] in REGION_ALIASES:
            return REGION_ALIASES[value[:3]]
    return "지역 미확인"


def save_store(db, category, store, menus):
    db.execute("INSERT OR IGNORE INTO categories(name) VALUES (?)", (category,))
    db.execute(
        """INSERT INTO stores
           SELECT ?, id, ?, ?, ?, ?, ?, ?, ? FROM categories WHERE name = ?""",
        (*store, category),
    )
    db.executemany(
        "INSERT INTO menus VALUES (?, ?, ?, ?, ?)",
        ((store[0], idx, *menu) for idx, menu in enumerate(menus, 1)),
    )


def import_chungbuk_menus(db):
    source = ROOT / "data" / "chungbuk_goodprice_20260923.csv"
    position = db.execute("SELECT COALESCE(MAX(source_position), 0) FROM stores").fetchone()[0]
    with source.open(encoding="utf-8", newline="") as handle:
        for index, row in enumerate(csv.DictReader(handle), position + 1):
            address = row["주소(도로명 주소)"]
            amount = int(row["가격"].replace(",", ""))
            store = (f"chungbuk-goodprice-20260923-{row['연번']}", row["업소명"], address,
                     region_of(address), None, None, None, index)
            save_store(db, "중식", store, [(row["주요품목"], f"{amount:,}원", amount)])


def import_rows(db, rows, delivery_rows, retrieved_at):
    db.executescript(SCHEMA)
    db.executemany("INSERT INTO metadata VALUES (?, ?)", [
        ("district", "대구광역시 중구"),
        ("retrieved_at", retrieved_at),
        ("source", SOURCE),
        ("documentation", REFERENCE),
    ])
    delivery_ids = {row["id"] for row in delivery_rows}
    daegu_details = {}
    for position, row in enumerate(rows, 1):
        linked_id = DAEGU_STORE_LINKS.get(row["OPENDATA_ID"])
        if linked_id in delivery_ids:
            daegu_details[linked_id] = row
            continue
        category = (row.get("FD_CS") or "").strip() or "미분류"
        address = row["GNG_CS"].strip()
        store = (row["OPENDATA_ID"], row["BZ_NM"].strip(), address, region_of(address),
                 row.get("MBZ_HR"), row.get("TLNO"), None, position)
        save_store(db, category, store, parse_menu(row.get("MNU")))
    for position, row in enumerate(delivery_rows, len(rows) + 1):
        region = region_of(row["address"], row.get("search_area", ""))
        details = daegu_details.get(row["id"], {})
        store = (row["id"], row["name"], row["address"], region, details.get("MBZ_HR"),
                 row.get("telephone") or details.get("TLNO"),
                 row["minimum"], position)
        menus = ((name, f"{price:,}원", price) for name, price in row["menus"])
        save_store(db, row["category"], store, menus)
        db.execute("INSERT INTO delivery_sources VALUES (?, ?, ?, ?, ?, ?)",
                   (row["id"], row["channel"], row["menu_url"], row.get("minimum_url"),
                    row["checked_at"], row.get("search_area")))


def minimum_source(minimum, channel):
    if minimum is None:
        return "unknown"
    return "verified" if channel else "default"


def read_catalog(db):
    db.row_factory = sqlite3.Row
    metadata = dict(db.execute("SELECT key, value FROM metadata"))
    cutoff = metadata.get("offline_source_position_max")
    params = (int(cutoff),) if cutoff is not None else ()
    store_filter = " WHERE s.source_position <= ?" if params else ""
    child_filter = " WHERE store_id IN (SELECT id FROM stores s" + store_filter + ")" if params else ""
    stores = {}
    query = """
        SELECT s.id, s.name, c.name AS category, s.address, s.region, s.hours, s.telephone,
               s.minimum_order_won AS minimum
        FROM stores s JOIN categories c ON s.category_id = c.id
    """
    for row in db.execute(query + store_filter + " ORDER BY s.source_position, s.id", params):
        stores[row["id"]] = {**dict(row), "menus": []}
    for row in db.execute("SELECT * FROM menus" + child_filter + " ORDER BY store_id, position", params):
        stores[row["store_id"]]["menus"].append(
            {"label": row["label"], "price": row["price_text"], "lowest": row["lowest_won"]}
        )
    for row in db.execute("SELECT * FROM delivery_sources" + child_filter, params):
        source = dict(row)
        store = stores[source.pop("store_id")]
        store["delivery"] = source
    for store in stores.values():
        channel = store.get("delivery", {}).get("channel")
        store["minimum_source"] = minimum_source(store["minimum"], channel)
        if store["minimum"] is not None:
            store["combinations"] = combinations_by_menu(store["menus"], store["minimum"])
    region_names = {store["region"] for store in stores.values()}
    return {"metadata": metadata,
            "regions": [region for region in (*REGIONS, "지역 미확인") if region in region_names],
            "stores": list(stores.values())}


def write_browser_catalog(catalog, path):
    path.parent.mkdir(exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(
        f"window.catalog = {json.dumps(catalog, ensure_ascii=False, separators=(',', ':'))};\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--input", type=Path, help="Import a saved API JSON response")
    mode.add_argument("--browser-only", action="store_true", help="Refresh the offline copy from the current SQLite database")
    args = parser.parse_args()
    db_path = ROOT / "data" / "restaurants.sqlite3"
    browser_path = ROOT / "dist" / "catalog.js"
    if args.browser_only or db_path.exists():
        existing = sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)
        try:
            if args.browser_only:
                catalog = read_catalog(existing)
                write_browser_catalog(catalog, browser_path)
                print(f"Saved {len(catalog['stores'])} stores to the offline catalog.")
                return
            if existing.execute("SELECT 1 FROM metadata WHERE key = 'demo_minimum_order_won'").fetchone():
                parser.exit(1, "The current database contains merged snapshots. Use --browser-only to refresh the offline catalog.\n")
        finally:
            existing.close()
    if args.input:
        raw = args.input.read_bytes()
        fetched = datetime.fromtimestamp(args.input.stat().st_mtime, timezone.utc)
    else:
        url = f"{SOURCE}?{urlencode({'mode': 'json', 'addr': DISTRICT})}"
        request = Request(url, headers={"Accept": "application/json", "User-Agent": "HanipPick/1.0"})
        with urlopen(request, timeout=20) as response:
            raw = response.read()
        fetched = datetime.now(timezone.utc)
    payload = json.loads(raw.decode("utf-8-sig"), strict=False)
    rows = payload.get("data")
    if payload.get("status") != "DONE" or not isinstance(rows, list) or not rows:
        raise SystemExit("No restaurant data returned by Daegu Food.")

    lotte = json.loads((db_path.parent / "lotteeatz.json").read_text(encoding="utf-8"))
    coupang = json.loads((db_path.parent / "coupangeats.json").read_text(encoding="utf-8"))
    delivery_rows = [
        *({**row, "category": "패스트푸드", "channel": "롯데잇츠 배달"} for row in lotte),
        *({**row, "channel": "쿠팡이츠 배달 · Apify 수집"} for row in coupang),
    ]
    db_path.parent.mkdir(exist_ok=True)
    staging = db_path.with_suffix(".tmp")
    staging.unlink(missing_ok=True)
    db = sqlite3.connect(staging)
    try:
        db.execute("PRAGMA foreign_keys = ON")
        with db:
            import_rows(db, rows, delivery_rows, fetched.isoformat(timespec="seconds"))
            import_chungbuk_menus(db)
        catalog = read_catalog(db)
    finally:
        db.close()
    staging.replace(db_path)
    write_browser_catalog(catalog, browser_path)
    print(f"Saved {len(catalog['stores'])} stores and {sum(len(s['menus']) for s in catalog['stores'])} menu entries.")


if __name__ == "__main__":
    main()

