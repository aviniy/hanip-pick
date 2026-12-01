"""Save public store fields and priced menus from an Apify JSON export."""
import argparse
from datetime import datetime
import json
from pathlib import Path

OUTPUT = Path(__file__).resolve().parent / "data" / "coupangeats.json"


def normalize_store(record):
    store_id = str(record.get("store_id", ""))
    minimum = record["minimum_order_amount"]
    name = (record.get("name") or "").strip()
    address = (record.get("address") or record.get("address_road") or "").strip()
    if (not store_id.isascii() or not store_id.isdecimal() or not name
            or record["currency"] != "KRW" or type(minimum) is not int or minimum <= 0):
        return None

    checked_at = datetime.fromisoformat(record["scraped_at"].replace("Z", "+00:00"))
    if checked_at.utcoffset() is None:
        raise ValueError(f"Missing collection time zone for store {store_id}.")
    menus = {}
    for item in record.get("menu") or []:
        label = (item.get("name") or "").strip()
        price = item.get("price")
        if label and type(price) is int and price > 0:
            menu_key = item.get("menu_item_id") or (label, price)
            menus.setdefault(menu_key, [label, price])

    categories = [category.strip() for category in (record.get("categories") or []) if category.strip()]
    return {
        "id": f"coupangeats-{store_id}",
        "name": name,
        "category": categories[0] if categories else "미분류",
        "address": address,
        "minimum": minimum,
        "menu_url": f"https://web.coupangeats.com/share?storeId={store_id}",
        "checked_at": checked_at.isoformat(timespec="seconds"),
        "search_area": (record.get("search_address_label") or "").strip(),
        "menus": list(menus.values()),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export", type=Path, nargs="+")
    args = parser.parse_args()
    previous = json.loads(OUTPUT.read_text(encoding="utf-8")) if OUTPUT.exists() else []
    stores = {store["id"]: store for store in previous}
    received = 0
    valid = 0
    for export in args.export:
        records = json.loads(export.read_text(encoding="utf-8-sig"))
        received += len(records)
        for record in records:
            if record.get("minimum_order_amount") is None:
                continue
            store = normalize_store(record)
            if not store:
                continue
            valid += 1
            old = stores.get(store["id"])
            if old is None or datetime.fromisoformat(store["checked_at"]) > datetime.fromisoformat(old["checked_at"]):
                stores[store["id"]] = store
    if not valid:
        raise SystemExit("No store with a valid delivery minimum was found.")

    temp = OUTPUT.with_suffix(".tmp")
    temp.write_text(json.dumps(list(stores.values()), ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8")
    temp.replace(OUTPUT)
    print(f"Read {received} results ({valid} valid). Saved {len(stores)} unique stores.")


if __name__ == "__main__":
    main()

