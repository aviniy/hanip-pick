from contextlib import closing
from pathlib import Path
import sqlite3

from import_catalog import REGIONS, minimum_source


STORE_SELECT = """
    SELECT s.id, s.name, c.name AS category, s.address, s.region, s.hours, s.telephone,
           s.minimum_order_won AS minimum, s.source_position, d.channel, d.checked_at
"""
STORE_FROM = """
    FROM stores s JOIN categories c ON c.id = s.category_id
    LEFT JOIN delivery_sources d ON d.store_id = s.id
"""
MENU_COLUMNS = """
    SELECT m.store_id, m.position, m.label, m.price_text AS price, m.lowest_won AS lowest
    FROM menus m
"""


def store_filters(region, category, store_ids):
    conditions, values = [], []
    for column, value in (("s.region", region), ("c.name", category)):
        if value is not None:
            conditions.append(f"{column} = ?")
            values.append(value)
    if store_ids is not None:
        conditions.append("s.id IN (" + ",".join("?" for _ in store_ids) + ")")
        values.extend(store_ids)
    return conditions, values


def where_clause(conditions):
    return " WHERE " + " AND ".join(conditions) if conditions else ""


def menu_record(row):
    menu = dict(row)
    store_id = menu.pop("store_id")
    menu["menu_id"] = f"{store_id}:{menu['position']}"
    return menu


class Catalog:
    def __init__(self, path):
        self.uri = Path(path).resolve().as_uri() + "?mode=ro"

    def connect(self):
        db = sqlite3.connect(self.uri, uri=True)
        db.row_factory = sqlite3.Row
        return closing(db)

    def health(self):
        with self.connect() as db:
            db.execute("SELECT s.id FROM stores s JOIN menus m ON m.store_id = s.id LIMIT 1").fetchone()

    def categories(self):
        with self.connect() as db:
            return [row[0] for row in db.execute("SELECT name FROM categories ORDER BY name")]

    def regions(self):
        with self.connect() as db:
            names = {row[0] for row in db.execute("SELECT DISTINCT region FROM stores")}
        return [name for name in (*REGIONS, *sorted(names.difference(REGIONS))) if name in names]

    def restaurant_page(self, region, category, store_ids, verified, sort, page, limit):
        conditions, values = store_filters(region, category, store_ids)
        verified_store = "d.store_id IS NOT NULL AND s.minimum_order_won IS NOT NULL"
        with self.connect() as db:
            db.execute("BEGIN")
            count, verified_count = db.execute(
                f"SELECT COUNT(*), COUNT(CASE WHEN {verified_store} THEN 1 END)"
                + STORE_FROM + where_clause(conditions), values
            ).fetchone()
            if verified:
                conditions.append(verified_store)
            total = verified_count if verified else count
            page = min(page, max(1, (total + limit - 1) // limit))
            joins = STORE_FROM
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='store_menu_stats'").fetchone():
                joins += " LEFT JOIN store_menu_stats stats ON stats.store_id = s.id"
                price = "stats.lowest_won"
            else:
                price = "(SELECT MIN(m.lowest_won) FROM menus m WHERE m.store_id=s.id)"
            ordering = {
                "default": "s.source_position, s.id",
                "name": "s.name COLLATE NOCASE, s.id",
                "price": "lowest NULLS LAST, s.name COLLATE NOCASE, s.id",
                "minimum": "s.minimum_order_won NULLS LAST, s.name COLLATE NOCASE, s.id",
            }[sort]
            rows = db.execute(
                STORE_SELECT + f", {price} AS lowest" + joins + where_clause(conditions)
                + f" ORDER BY {ordering} LIMIT ? OFFSET ?", (*values, limit, (page - 1) * limit)
            )
            restaurants = []
            for row in rows:
                menus = db.execute(MENU_COLUMNS + " WHERE m.store_id=? ORDER BY m.position LIMIT 2", (row["id"],))
                store = {**dict(row), "menus": [menu_record(menu) for menu in menus]}
                restaurants.append(restaurant_summary(store))
            return {"restaurants": restaurants, "total": total, "unfiltered_total": count,
                    "verified_total": verified_count, "page": page, "limit": limit}

    def restaurants(self, region=None, category=None, restaurant_id=None, *, store_ids=None):
        if store_ids is not None and not store_ids:
            return []
        conditions, values = store_filters(region, category, store_ids)
        if restaurant_id is not None:
            conditions.append("s.id = ?")
            values.append(restaurant_id)
        where = where_clause(conditions)
        with self.connect() as db:
            # 가게와 메뉴를 같은 SQLite 스냅샷에서 읽는다.
            db.execute("BEGIN")
            stores = {
                row["id"]: {**dict(row), "menus": []}
                for row in db.execute(STORE_SELECT + STORE_FROM + where + " ORDER BY s.source_position, s.id", values)
            }
            menus = MENU_COLUMNS + " JOIN stores s ON s.id = m.store_id JOIN categories c ON c.id = s.category_id"
            for row in db.execute(menus + where + " ORDER BY m.store_id, m.position", values):
                stores[row["store_id"]]["menus"].append(menu_record(row))
            if restaurant_id in stores and db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='public_menu_sources'"
            ).fetchone():
                stores[restaurant_id]["menu_sources"] = [dict(row) for row in db.execute(
                    "SELECT source, snapshot_date, source_url FROM public_menu_sources WHERE store_id = ?"
                    " ORDER BY snapshot_date DESC, source", (restaurant_id,)
                )]
        return list(stores.values())


def restaurant_summary(store, previews=None):
    result = {key: value for key, value in store.items() if key not in ("menus", "channel", "checked_at")}
    result["delivery"] = (
        {"channel": store["channel"], "checked_at": store["checked_at"]} if store["channel"] else None
    )
    result["minimum_source"] = minimum_source(store["minimum"], store["channel"])
    menus = store["menus"]
    if "lowest" not in result:
        result["lowest"] = min((m["lowest"] for m in menus if m["lowest"] is not None), default=None)
    result["menus"] = (menus if previews is None else previews)[:2]
    return result
