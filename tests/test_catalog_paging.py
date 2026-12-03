import sqlite3

import pytest

from app import create_app
from import_catalog import SCHEMA, read_catalog, save_store
from services.database_service import Catalog


@pytest.fixture
def catalog_path(tmp_path):
    path = tmp_path / "catalog.sqlite3"
    db = sqlite3.connect(path)
    with db:
        db.executescript(SCHEMA)
        for pos, (key, name, minimum, region) in enumerate([
            ("first", "다 식당", 14000, "서울"), ("second", "나 식당", 10000, "서울"),
            ("third", "가 식당", 7500, "경기"), ("fourth", "라 식당", None, "경기"),
        ], 1):
            menus = [("정식", "12,000원", 12000), ("김치찌개", "8,000원", 8000)]
            if key == "second":
                menus.append(("공깃밥", "1,000원", 1000))
            save_store(db, "한식", (key, name, "", region, None, None, minimum, pos), menus)
        db.execute("INSERT INTO delivery_sources VALUES ('third','배달','https://example.com',NULL,'2026-01-01',NULL)")
        db.execute("INSERT INTO delivery_sources VALUES ('fourth','배달','https://example.com',NULL,'2026-01-01',NULL)")
    db.close()
    return path


@pytest.mark.parametrize("with_stats", [False, True])
def test_global_sort_counts_and_bounded_preview(catalog_path, tmp_path, with_stats):
    if with_stats:
        db = sqlite3.connect(catalog_path)
        with db:
            db.execute("CREATE TABLE store_menu_stats(store_id TEXT PRIMARY KEY, lowest_won INTEGER)")
            db.execute("INSERT INTO store_menu_stats SELECT store_id,MIN(lowest_won) FROM menus GROUP BY store_id")
        db.close()
    client = create_app(catalog_path, tmp_path / "accounts.sqlite3").test_client()
    first = client.get("/api/restaurants?limit=1&sort=price").json
    assert (first["total"], first["verified_total"], first["page"]) == (4, 1, 1)
    store, = first["restaurants"]
    assert (store["id"], store["lowest"], store["minimum_source"]) == ("second", 1000, "default")
    assert [m["menu_id"] for m in store["menus"]] == ["second:1", "second:2"]
    last = client.get("/api/restaurants?limit=2&page=999&sort=minimum").json
    assert last["page"] == 2 and [s["id"] for s in last["restaurants"]] == ["fourth", "first"]
    assert [(s["minimum"], s["minimum_source"]) for s in last["restaurants"]] == [(10000, "default"), (14000, "default")]
    verified = client.get("/api/restaurants?region=경기&category=한식&verified=1").json
    assert (verified["total"], verified["unfiltered_total"]) == (1, 2)
    assert verified["restaurants"][0]["minimum_source"] == "verified"
    favorites = client.get("/api/restaurants?id=third&id=first&id=absent&sort=name").json
    assert [s["id"] for s in favorites["restaurants"]] == ["third", "first"]
    assert client.get("/api/restaurants?limit=999").status_code == 400
    assert client.get("/api/restaurants?page=bad").status_code == 400


def test_default_minimum_in_detail_and_offline_combinations(catalog_path, tmp_path):
    client = create_app(catalog_path, tmp_path / "accounts.sqlite3").test_client()
    detail = client.get("/api/restaurants/fourth").json["restaurant"]
    with Catalog(catalog_path).connect() as db:
        offline = next(s for s in read_catalog(db)["stores"] if s["id"] == "fourth")
    for store in (detail, offline):
        assert store["minimum"] == 10000 and store["minimum_source"] == "default"
        assert store["delivery"]["channel"] == "배달"
    assert offline["combinations"]


def test_source_details_and_selected_menu_ids(catalog_path, tmp_path):
    db = sqlite3.connect(catalog_path)
    with db:
        db.execute("CREATE TABLE public_menu_sources(store_id, source, snapshot_date, source_url)")
        db.execute("INSERT INTO public_menu_sources VALUES ('second','공공 메뉴','2021-12-31','https://example.com/menu')")
    db.close()
    catalog = Catalog(catalog_path)
    assert catalog.restaurants(store_ids=[]) == []
    selected = catalog.restaurants(region="서울", store_ids=["second", "third"])
    assert [store["id"] for store in selected] == ["second"]
    assert selected[0]["menus"][-1]["menu_id"] == "second:3"
    client = create_app(catalog_path, tmp_path / "accounts.sqlite3").test_client()
    detail = client.get("/api/restaurants/second").json["restaurant"]
    assert detail["menu_sources"] == [{
        "source": "공공 메뉴", "snapshot_date": "2021-12-31", "source_url": "https://example.com/menu",
    }]


def test_verified_search_and_home_filter_before_ranking(catalog_path, tmp_path):
    client = create_app(catalog_path, tmp_path / "accounts.sqlite3").test_client()
    for response in [client.post("/api/recommend", json={"query": "정식", "verified": True}),
                     client.get("/api/feed?verified=1")]:
        assert response.status_code == 200
        matches = response.json["results"] + response.json["unavailable"]
        assert [entry["restaurant"]["id"] for entry in matches] == ["third"]
    assert client.get("/api/feed?verified=yes").status_code == 400
    assert client.post("/api/recommend", json={"query": "정식", "verified": "false"}).status_code == 400
