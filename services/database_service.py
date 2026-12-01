from contextlib import closing
from pathlib import Path
import sqlite3

from import_catalog import REGIONS


STORE_COLUMNS = """
    SELECT s.id, s.name, c.name AS category, s.address, s.region, s.hours, s.telephone,
           s.minimum_order_won AS minimum, s.source_position, d.channel, d.checked_at
    FROM stores s JOIN categories c ON c.id = s.category_id
    LEFT JOIN delivery_sources d ON d.store_id = s.id
"""
MENU_COLUMNS = """
    SELECT m.store_id, m.position, m.label, m.price_text AS price, m.lowest_won AS lowest
    FROM menus m
"""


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

    def restaurants(self, region=None, category=None, restaurant_id=None):
        conditions, values = [], []
        for column, value in (("s.region", region), ("c.name", category), ("s.id", restaurant_id)):
            if value is not None:
                conditions.append(f"{column} = ?")
                values.append(value)
        where = " WHERE " + " AND ".join(conditions) if conditions else ""
        with self.connect() as db:
            # 가게와 메뉴를 같은 SQLite 스냅샷에서 읽는다.
            db.execute("BEGIN")
            stores = {
                row["id"]: {**dict(row), "menus": []}
                for row in db.execute(STORE_COLUMNS + where + " ORDER BY s.source_position, s.id", values)
            }
            menus = MENU_COLUMNS + " JOIN stores s ON s.id = m.store_id JOIN categories c ON c.id = s.category_id"
            for row in db.execute(menus + where + " ORDER BY m.store_id, m.position", values):
                menu = dict(row)
                store_id = menu.pop("store_id")
                # 기존 (store_id, position) 기본 키를 API의 문자열 식별자로 사용한다.
                menu["menu_id"] = f"{store_id}:{menu['position']}"
                stores[store_id]["menus"].append(menu)
        return list(stores.values())


def restaurant_summary(store, previews=None):
    result = {key: value for key, value in store.items() if key not in ("menus", "channel", "checked_at")}
    result["delivery"] = (
        {"channel": store["channel"], "checked_at": store["checked_at"]} if store["channel"] else None
    )
    menus = store["menus"]
    result["lowest"] = min((m["lowest"] for m in menus if m["lowest"] is not None), default=None)
    result["menus"] = (menus if previews is None else previews)[:2]
    return result
