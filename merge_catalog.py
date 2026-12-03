"""Merge a restaurant snapshot without invalidating saved store and menu identifiers."""

import argparse
from contextlib import closing
import html
from itertools import groupby
import os
from pathlib import Path
import sqlite3
import tempfile
import unicodedata

from import_catalog import DEFAULT_MINIMUM_WON, ROOT, SCHEMA


PUBLIC_SCHEMA = """
    CREATE TABLE public_menu_sources (
        store_id TEXT PRIMARY KEY REFERENCES stores(id) ON DELETE CASCADE,
        source TEXT NOT NULL, snapshot_date TEXT NOT NULL, source_url TEXT NOT NULL
    ) WITHOUT ROWID;
    CREATE TABLE store_menu_stats (
        store_id TEXT PRIMARY KEY REFERENCES stores(id) ON DELETE CASCADE,
        lowest_won INTEGER
    ) WITHOUT ROWID;
"""


def normalized(text):
    return "".join(c for c in unicodedata.normalize("NFKC", html.unescape(text)).casefold() if c.isalnum())


def location_key(name, address, region):
    # A city or district alone cannot distinguish branches.
    parts = unicodedata.normalize("NFKC", address).casefold().split()
    if len(parts) < 3 or not any(c.isdigit() for c in address):
        return None
    if parts[0] == region or parts[0].endswith(("특별시", "광역시", "특별자치시", "도")):
        parts = parts[1:]
    return normalized(name), region, " ".join(parts)


def has_table(db, schema, name):
    return db.execute(f"SELECT 1 FROM {schema}.sqlite_master WHERE type='table' AND name=?", (name,)).fetchone()


def copy_stores(db):
    db.execute("INSERT OR IGNORE INTO categories(name) SELECT name FROM incoming.categories ORDER BY id")
    categories = {name: id_ for id_, name in db.execute("SELECT id,name FROM categories")}
    order = db.execute("SELECT COALESCE(MAX(source_position),0) FROM stores").fetchone()[0]
    ids, addresses = {}, {}
    for id_, name, address, region in db.execute("SELECT id,name,address,region FROM stores"):
        ids[id_] = (normalized(name), normalized(address))
        if key := location_key(name, address, region):
            addresses[key] = id_
    aliases = {}
    for row in db.execute("""
        SELECT s.id,c.name,s.name,s.address,s.region,s.hours,s.telephone,s.minimum_order_won
        FROM incoming.stores s JOIN incoming.categories c ON c.id=s.category_id
        ORDER BY s.source_position,s.id
    """):
        incoming_id, category, name, address, region, hours, telephone, minimum = row
        identity = normalized(name), normalized(address)
        key = location_key(name, address, region)
        if incoming_id in ids:
            if ids[incoming_id] != identity:
                raise ValueError(f"Conflicting store ID: {incoming_id}")
            target = incoming_id
        elif key and key in addresses:
            target = addresses[key]
        else:
            target = incoming_id
            order += 1
            db.execute("INSERT INTO stores VALUES (?,?,?,?,?,?,?,?,?)",
                       (target, categories[category], name, address, region, hours, telephone, minimum, order))
            ids[target] = identity
            if key:
                addresses[key] = target
        aliases[incoming_id] = target
    return aliases


def copy_menus(db, aliases):
    entries = db.execute("""
        SELECT store_id,position,label,price_text,lowest_won FROM incoming.menus
        ORDER BY store_id,position
    """)
    for source, menus in groupby(entries, key=lambda row: row[0]):
        target = aliases[source]
        previous = db.execute(
            "SELECT position,label,price_text,lowest_won FROM menus WHERE store_id=?", (target,)
        ).fetchall()
        used = {position for position, *_ in previous}
        known = {(label.strip(), price, amount) for _, label, price, amount in previous}
        occupied_labels = {label.strip() for _, label, _, _ in previous}
        maximum = max(used, default=0)
        additions = []
        for _, position, label, price, amount in menus:
            key = label.strip(), price, amount
            if key in known or label.strip() in occupied_labels:
                continue
            if position in used:
                position = maximum + 1
            used.add(position)
            maximum = max(maximum, position)
            known.add(key)
            additions.append((target, position, label, price, amount))
        db.executemany("INSERT INTO menus VALUES (?,?,?,?,?)", additions)


def merge(db):
    for table in ("categories", "stores", "menus", "delivery_sources", "metadata"):
        db.execute(f"INSERT INTO {table} SELECT * FROM base.{table}")
    if has_table(db, "base", "public_menu_sources"):
        db.execute("INSERT INTO public_menu_sources SELECT * FROM base.public_menu_sources")
    db.execute("""INSERT OR IGNORE INTO metadata
                  SELECT 'offline_source_position_max',COALESCE(MAX(source_position),0) FROM stores""")
    aliases = copy_stores(db)
    copy_menus(db, aliases)
    for row in db.execute("SELECT * FROM incoming.delivery_sources"):
        target = aliases[row[0]]
        # A later measured minimum can replace a previously assigned demo default.
        db.execute("""UPDATE stores SET minimum_order_won=(
                          SELECT minimum_order_won FROM incoming.stores WHERE id=?
                      ) WHERE id=? AND NOT EXISTS(SELECT 1 FROM delivery_sources WHERE store_id=?)
                      AND (SELECT minimum_order_won FROM incoming.stores WHERE id=?) IS NOT NULL""",
                   (row[0], target, target, row[0]))
        db.execute("INSERT OR IGNORE INTO delivery_sources VALUES (?,?,?,?,?,?)", (target, *row[1:]))
    if has_table(db, "incoming", "public_menu_sources"):
        db.executemany("INSERT OR IGNORE INTO public_menu_sources VALUES (?,?,?,?)",
                       ((aliases[id_], source, day, url) for id_, source, day, url in
                        db.execute("SELECT store_id,source,snapshot_date,source_url FROM incoming.public_menu_sources")))
    db.execute("UPDATE stores SET minimum_order_won=? WHERE minimum_order_won IS NULL", (DEFAULT_MINIMUM_WON,))
    db.execute("INSERT OR REPLACE INTO metadata VALUES ('demo_minimum_order_won',?)", (str(DEFAULT_MINIMUM_WON),))
    db.execute("""INSERT INTO store_menu_stats SELECT s.id,MIN(m.lowest_won)
                  FROM stores s LEFT JOIN menus m ON m.store_id=s.id GROUP BY s.id""")
    db.execute("CREATE INDEX stores_region_category ON stores(region,category_id)")
    db.execute("CREATE INDEX stores_order ON stores(source_position,id)")
    db.execute("ANALYZE main")


def merge_files(catalog, incoming):
    catalog, incoming = catalog.resolve(strict=True), incoming.resolve(strict=True)
    if catalog.samefile(incoming):
        raise ValueError("Specify a separate incoming database.")
    stamp = catalog.stat().st_mtime_ns
    fd, filename = tempfile.mkstemp(prefix="restaurants-merge-", suffix=".tmp", dir=catalog.parent)
    os.close(fd)
    staging = Path(filename)
    try:
        with closing(sqlite3.connect(staging.as_uri(), uri=True)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA foreign_keys=ON")
            for name, path in (("base", catalog), ("incoming", incoming)):
                db.execute(f"ATTACH DATABASE ? AS {name}", (path.as_uri() + "?mode=ro",))
            db.executescript(SCHEMA + PUBLIC_SCHEMA)
            with db:
                merge(db)
            if db.execute("PRAGMA integrity_check").fetchone() != ("ok",) or db.execute("PRAGMA foreign_key_check").fetchone():
                raise ValueError("Merged database failed integrity checks.")
            stores, measured = db.execute("SELECT (SELECT count(*) FROM stores),count(*) FROM delivery_sources").fetchone()
            menus = db.execute("SELECT count(*) FROM menus").fetchone()[0]
        if catalog.stat().st_mtime_ns != stamp:
            raise RuntimeError("Catalog changed during import. Retry with the latest database.")
        staging.replace(catalog)
    finally:
        staging.unlink(missing_ok=True)
    return stores, menus, measured


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--catalog", type=Path, default=ROOT / "data" / "restaurants.sqlite3")
    args = parser.parse_args()
    n, m, measured = merge_files(args.catalog, args.input)
    print(f"{n:,} stores, {m:,} menu rows, {measured:,} measured minimums.")
