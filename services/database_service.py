from contextlib import closing
from functools import lru_cache
from pathlib import Path
import re
import sqlite3

from import_catalog import MINIMUM_COLUMNS, REGIONS, REGION_ALIASES, VERIFIED_MINIMUM


STORE_SELECT = f"""
    SELECT s.id, s.name, c.name AS category, s.address, s.region, s.hours, s.telephone,
           {MINIMUM_COLUMNS}, s.source_position, d.channel, d.checked_at
"""
STORE_FROM = """
    FROM stores s JOIN categories c ON c.id = s.category_id
    LEFT JOIN delivery_sources d ON d.store_id = s.id
"""
MENU_COLUMNS = """
    SELECT m.store_id, m.position, m.label, m.price_text AS price, m.lowest_won AS lowest
    FROM menus m
"""


ADDRESS_REGIONS = {base + suffix for base in (*REGIONS, *REGION_ALIASES)
                   for suffix in ("", "시", "도", "특별시", "광역시", "특별자치시", "특별자치도")}
DISTRICT_PART = re.compile(r"[가-힣]{1,12}[시군구]")


def address_district(address):
    fields = (address or "").split(maxsplit=3)
    if fields and fields[0] in ADDRESS_REGIONS:
        fields = fields[1:]
    if not fields or not DISTRICT_PART.fullmatch(fields[0]):
        return ""
    if fields[0].endswith("시") and len(fields) > 1 and fields[1].endswith("구") and DISTRICT_PART.fullmatch(fields[1]):
        return f"{fields[0]} {fields[1]}"
    return fields[0]


def store_filters(region, category, store_ids, district=None):
    conditions, values = [], []
    for column, value in (("s.region", region), ("c.name", category)):
        if value is not None:
            conditions.append(f"{column} = ?")
            values.append(value)
    if district:
        conditions.append("instr(district_name(s.address) || ' ', ? || ' ') = 1")
        values.append(district)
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
        db.create_function("district_name", 1, address_district, deterministic=True)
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

    @lru_cache(maxsize=32)
    def districts(self, region):
        with self.connect() as db:
            areas = {district for (district,) in db.execute(
                "SELECT DISTINCT district_name(address) FROM stores WHERE region = ?", (region,)) if district}
        areas.update(area.split()[0] for area in tuple(areas))
        return sorted(areas)

    def has_named_item(self, terms, region, category, verified, district=None):
        conditions, values = store_filters(region, category, None, district)
        if verified:
            conditions.append(VERIFIED_MINIMUM)
        placeholders = ", ".join("?" for _ in terms)
        conditions.append(
            f"(lower(replace(s.name, ' ', '')) IN ({placeholders}) OR EXISTS "
            f"(SELECT 1 FROM menus m WHERE m.store_id = s.id AND lower(replace(m.label, ' ', '')) IN ({placeholders})))"
        )
        with self.connect() as db:
            return db.execute("SELECT 1" + STORE_FROM + where_clause(conditions) + " LIMIT 1",
                              (*values, *terms, *terms)).fetchone() is not None

    def restaurant_page(self, region, category, store_ids, verified, sort, page, limit, *, district=None):
        conditions, values = store_filters(region, category, store_ids, district)
        with self.connect() as db:
            db.execute("BEGIN")
            count, verified_count = db.execute(
                f"SELECT COUNT(*), COUNT(CASE WHEN {VERIFIED_MINIMUM} THEN 1 END)"
                + STORE_FROM + where_clause(conditions), values
            ).fetchone()
            if verified:
                conditions.append(VERIFIED_MINIMUM)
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
                "minimum": "minimum, s.name COLLATE NOCASE, s.id",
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
    menus = store["menus"]
    if "lowest" not in result:
        result["lowest"] = min((m["lowest"] for m in menus if m["lowest"] is not None), default=None)
    result["menus"] = (menus if previews is None else previews)[:2]
    return result
