import pytest

from app import create_app
from recommend_combinations import best_order
from services.recommendation_service import group_request


@pytest.fixture
def app(tmp_path):
    return create_app(accounts_database=tmp_path / "accounts.sqlite3")


def signup(client, username):
    token = client.get("/api/account").json["csrf_token"]
    res = client.post("/api/account/signup", headers={"X-CSRF-Token": token}, json={
        "username": username, "password": "demo-test-password", "region": "충북", "choices": {"cuisine": ["한식"]},
    })
    assert res.status_code == 201
    return {"X-CSRF-Token": res.json["csrf_token"]}


def test_personal_library_and_demo_checkout(app):
    first, other = app.test_client(), app.test_client()
    assert first.get("/api/account/library").status_code == 401
    headers = signup(first, "first_demo")
    other_headers = signup(other, "other_demo")
    store = next(s for s in first.get("/api/restaurants?region=충북").json["restaurants"] if s["name"] == "찌개대장")
    sid = store["id"]
    detail = first.get("/api/restaurants/" + sid).json["restaurant"]
    menu = next(m for m in detail["menus"] if m["orderable"] and m["lowest"] >= store["minimum"])
    cheap = next(m for m in detail["menus"] if m["orderable"] and m["lowest"] < store["minimum"])
    root = "/api/account/"
    assert first.put(root+"favorite", json={"store_id": sid, "saved": True}).status_code == 403
    for _ in range(2):
        assert first.put(root+"favorite", headers=headers, json={"store_id": sid, "saved": True}).json["saved"]
    address = "한입시 시연로 12"
    payload = {"store_id": sid, "order_id": "a"*32, "address": address, "quantities": {menu["menu_id"]: 1}, "total": 1}
    assert first.post(root+"orders", headers=headers, json=payload).status_code == 400
    assert first.put(root+"address", headers=headers, json={"address": address}).json["address"] == address
    for quantities in ({cheap["menu_id"]: 1}, {"wrong:1": 2}, {menu["menu_id"]: -1}, {menu["menu_id"]: True}):
        assert first.post(root+"orders", headers=headers, json={**payload, "quantities": quantities}).status_code == 400
    for _ in range(2):
        order = first.post(root+"orders", headers=headers, json=payload).json["order"]
        assert order["total"] == menu["lowest"] and order["address"] == address
    assert first.post(root+"orders", headers=headers, json={**payload, "quantities": {menu["menu_id"]: 2}}).status_code == 409
    first.put(root+"address", headers=headers, json={"address": "새 시연 주소"})
    saved = first.get(root+"library").json
    assert saved["favorites"] == [sid] and saved["orders"] == [order] and saved["address"] == "새 시연 주소"
    private = other.get(root+"library")
    assert private.cache_control.no_store and not private.json["orders"] and not private.json["favorites"] and not private.json["address"]
    assert other.post(root+"orders", headers=other_headers, json=payload).status_code == 400
    assert not first.put(root+"favorite", headers=headers, json={"store_id": sid, "saved": False}).json["saved"]


def test_pass_applies_only_to_todays_feed(app, monkeypatch):
    client = app.test_client()
    h = signup(client, "pass_demo")
    root = "/api/account/"
    search = lambda: client.post("/api/recommend", json={"query": "짜장면", "region": "충북"}).json
    before = search()
    store = before["unavailable"][0]["restaurant"]
    data = {"store_id": store["id"], "menu_id": store["menus"][0]["menu_id"]}
    assert client.put(root+"pass", headers=h, json=data).json["passes"] == ["짜장면"]
    feed = lambda: client.get("/api/feed?region=충북&category=중식").json
    assert not feed()["unavailable"] and search() == before
    assert client.put(root+"pass", headers=h, json={"restore": "짜장면"}).json["passes"] == []
    assert feed()["unavailable"]
    client.put(root+"pass", headers=h, json=data)
    monkeypatch.setattr("services.demo.korea_day", lambda: "2100-01-01")
    assert client.get(root+"library").json["passes"] == [] and feed()["unavailable"]


def test_group_orders_count_mains_and_keep_per_person_caps(app):
    assert group_request("셋이 인당 8천 원") == ("", 3, 8000)
    assert group_request("친구랑 둘이 만 원씩") == ("", 2, 10000)
    assert group_request("2명 인당 1만 5천원 이하 피자") == ("피자", 2, 15000)
    assert group_request("1인세트")[0] == "1인세트"
    items = [("main", 7000, 1, True), ("rice", 1000, 0, False)]
    assert best_order(items, 8000, people=2)[0] == 14000
    assert best_order(items, 8000, budget=13000, people=2) is None
    client = app.test_client()
    data = client.post("/api/recommend", json={"region": "충북", "query": "둘이서 인당 만 원"}).json
    assert data["people"] == 2 and data["budget"] == 20000 and data["results"]
    for order in data["results"]:
        assert order["minimum_order"] <= order["total_price"] <= 20000
        assert order["per_person"] == (order["total_price"]+1)//2
        assert sum(m["quantity"] for m in order["menus"] if m["is_preferred"]) >= 2
    assert client.post("/api/recommend", json={"query":"7명 인당 만원"}).status_code == 400
