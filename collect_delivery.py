"""Save verified delivery figures from two public LOTTE EATZ order pages."""
from datetime import datetime, timezone
import json
from pathlib import Path
import re
from urllib.request import Request, urlopen

OUTPUT = Path(__file__).resolve().parent / "data" / "lotteeatz.json"
STORE_IDS = ("12129", "11210")
ORIGIN = "https://www.lotteeatz.com"
DETAIL = "MNU_0000000000003798?categoryId=DCT_0000000000000280&parentCategoryId=0"
STORE_JSON = re.compile(r"\bvar\s+store\s*=\s*(?=\{)")
LD_JSON = re.compile(r'<script\s+type="application/ld\+json"\s*>(.*?)</script>', re.DOTALL)


def fetch(url):
    request = Request(url, headers={"Accept": "text/html", "User-Agent": "HanipPick/1.0"})
    with urlopen(request, timeout=15) as response:
        return response.read().decode("utf-8")


def collect(store_id):
    menu_url = f"{ORIGIN}/hsv/products/10/{store_id}"
    minimum_url = f"{menu_url}/menu/{DETAIL}"
    details = fetch(minimum_url)
    inline_store = STORE_JSON.search(details)
    if inline_store is None:
        raise ValueError(f"No order settings found for LOTTE EATZ store {store_id}.")
    order_store, _ = json.JSONDecoder().raw_decode(details[inline_store.end():])
    minimum = (order_store.get("delivery") or {}).get("minAmt")
    if order_store["storecd"] != store_id or type(minimum) is not int or minimum <= 0:
        raise ValueError(f"No verified delivery minimum for LOTTE EATZ store {store_id}.")

    structured = (json.loads(script) for script in LD_JSON.findall(fetch(menu_url)))
    restaurant = next((doc for doc in structured if doc.get("@type") == "Restaurant"), None)
    if not restaurant or restaurant["identifier"]["value"] != store_id:
        raise ValueError(f"No delivery menu found for LOTTE EATZ store {store_id}.")

    menus = {}
    for section in restaurant["hasMenu"]["hasMenuSection"]:
        for item in section["hasMenuItem"]:
            offer = item["offers"]
            if offer["priceCurrency"] == "KRW" and offer["availability"] == "https://schema.org/InStock":
                price = int(offer["price"])
                if price > 0:
                    menus.setdefault(item["name"].strip(), price)
    if not menus:
        raise ValueError(f"No available priced dishes found for LOTTE EATZ store {store_id}.")

    brand = restaurant["brand"]["name"]
    branch = order_store["storeNm"].strip()
    return {
        "id": f"lotteeatz-{store_id}",
        "name": f"{brand} {branch.removesuffix('점')}점",
        "address": restaurant["address"]["streetAddress"],
        "telephone": restaurant["telephone"].strip(),
        "minimum": minimum,
        "menu_url": menu_url,
        "minimum_url": minimum_url,
        "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "menus": list(menus.items()),
    }


def main():
    data = [collect(store_id) for store_id in STORE_IDS]
    temp = OUTPUT.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(OUTPUT)
    print(f"Verified delivery minimums and menu prices for {len(data)} stores.")


if __name__ == "__main__":
    main()

