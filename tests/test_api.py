import json
import sqlite3

import pytest

from app import create_app
from import_catalog import SCHEMA, save_store
from services.taste_analysis import MenuMatcher, analyze_taste


@pytest.fixture
def database(tmp_path):
    path = tmp_path / "sample.sqlite3"
    db = sqlite3.connect(path)
    with db:
        db.executescript(SCHEMA)
        save_store(db, "한식", ("first", "우리 식당", "", "서울", None, None, 10000, 1), [
            ("삼겹살", "8,000원", 8000),
            ("오징어튀김", "2,000원", 2000),
            ("공깃밥", "3,000원", 3000),
            ("리뷰 이벤트 참여", "1,000원", 1000),
            ("매운 삼겹살", "10,000원", 10000),
            ("삼겹살 곱빼기", "9,000~12,000원", 9000),
            ("매운 새우볶음밥", "2,000원", 2000),
            ("비밀 정식", "11,000원", 11000),
        ])
        save_store(db, "패스트푸드", ("second", "다른 식당", "", "부산", None, None, 12000, 2), [
            ("우삼겹 버거", "7,000원", 7000),
            ("감자튀김", "5,000원", 5000),
            ("원조치킨", "13,000원", 13000),
        ])
        save_store(db, "한식", ("unknown", "매장 식사", "", "서울", None, None, None, 3), [
            ("삼겹살", "9,000원", 9000),
        ])
    db.close()
    return path


@pytest.fixture
def client(database, tmp_path):
    return create_app(database, accounts_database=tmp_path / "accounts.sqlite3").test_client()


def test_catalog_reads_existing_ids_and_filters(client):
    assert client.get("/api/health").json == {
        "success": True, "database": "ok", "recommendation": "local",
    }
    assert client.get("/api/categories").json["categories"] == ["패스트푸드", "한식"]
    assert client.get("/api/regions").json["regions"] == ["서울", "부산"]
    listing = client.get("/api/restaurants", query_string={"region": "서울", "category": "한식"})
    assert [store["id"] for store in listing.json["restaurants"]] == ["first", "unknown"]
    assert client.get("/api/restaurants", query_string={"region": "서울' OR 1=1 --"}).json["restaurants"] == []
    detail = client.get("/api/restaurants/first").json["restaurant"]
    assert len(detail["menus"]) == 8 and detail["menus"][0]["menu_id"] == "first:1"
    assert client.get("/api/restaurants/bogus").status_code == 404
    assert client.get("/").status_code == 200
    assert client.get("/app.js").status_code == 200
    assert client.get("/account.js").status_code == 200
    assert client.get("/.env").status_code == 404


@pytest.mark.parametrize("payload", [
    {}, {"query": " "}, {"query": "x" * 101}, {"query": 3}, {"query": "삼겹살", "budget": True},
    {"query": "삼겹살", "budget": 0}, {"query": "삼겹살", "sort": []},
    {"query": "삼겹살", "region": []}, [], {"query": "abc\x00def"}, {"query": "\ud800"},
])
def test_invalid_request(client, payload):
    response = client.post("/api/recommend", data=json.dumps(payload), content_type="application/json")
    assert response.status_code == 400
    assert response.json["success"] is False


def test_invalid_http_body_and_database_errors(client, tmp_path):
    assert client.post("/api/recommend", data="hi").status_code == 415
    assert client.post("/api/recommend", data="{", content_type="application/json").status_code == 400
    assert client.post("/api/recommend", json={"query": "x" * 9000}).status_code == 413
    missing = tmp_path / "missing.sqlite3"
    assert create_app(missing, accounts_database=tmp_path / "missing-accounts.sqlite3").test_client().get("/api/health").status_code == 503
    assert not missing.exists()


def test_literal_search_default_minimum_and_no_results(client):
    result = client.post("/api/recommend", json={"query": "삼겹살"}).json
    assert result["mode"] == "local"
    orders = {combo["restaurant_id"]: combo for combo in result["results"]}
    assert set(orders) == {"first", "unknown"}
    assert orders["first"]["total_price"] == 10000
    assert orders["unknown"]["minimum_order"] == 10000
    assert orders["unknown"]["total_price"] == 18000
    assert not result["unavailable"]
    exact = client.post("/api/recommend", json={"query": "비밀 정식"}).json
    assert exact["results"][0]["menus"][0]["name"] == "비밀 정식"
    chicken = client.post("/api/recommend", json={"query": "원조치킨"}).json
    assert chicken["budget"] is None
    assert chicken["results"][0]["menus"][0]["name"] == "원조치킨"
    empty = client.post("/api/recommend", json={"query": "없는데이터", "region": "서울"}).json
    assert not empty["results"] and not empty["unavailable"]
    name = client.post("/api/recommend", json={"query": "우리 식당"}).json
    assert name["unavailable"][0]["status"] == "name_match"


def test_broad_meat_search_uses_local_tags_without_network(client, monkeypatch):
    def disallow_connection(*_args, **_kwargs):
        pytest.fail("Local recommendation attempted a network connection")

    monkeypatch.delenv("AI_API_KEY", raising=False)
    monkeypatch.setattr("socket.create_connection", disallow_connection)
    monkeypatch.setattr("socket.socket.connect", disallow_connection)
    result = client.post("/api/recommend", json={"query": "고기 먹고 싶어"}).json
    assert result["success"] and result["mode"] == "local"
    assert "고기" in result["analysis"]["preferred_categories"]
    lines_by_store = {
        order["restaurant_id"]: [line for line in order["menus"] if line["is_preferred"]]
        for order in result["results"]
    }
    assert any("삼겹살" in line["name"] for line in lines_by_store["first"])
    assert any("우삼겹" in line["name"] for line in lines_by_store["second"])
    for lines in lines_by_store.values():
        assert any("고기" in line["matched_preferences"] for line in lines)
        assert all(line["reason"] for line in lines)


def test_combines_preferred_flavor_ingredient_and_korean_budget(client):
    result = client.post("/api/recommend", json={
        "query": "매운 고기 먹고 싶어. 해산물 빼고 1만 5천 원 이내",
        "region": "서울",
        "category": "한식",
    }).json
    assert result["budget"] == 15000
    assert result["analysis"]["budget"] == 15000
    assert "고기" in result["analysis"]["preferred_categories"]
    assert "매운맛" in result["analysis"]["preferred_flavors"]
    assert "해산물" in result["analysis"]["excluded_ingredients"]
    order, = result["results"]
    assert order["restaurant_id"] == "first"
    assert order["total_price"] == 10000
    assert [line["name"] for line in order["menus"]] == ["매운 삼겹살"]


def test_exclusion_synonyms_and_budget_are_applied_before_optimization(client):
    request = {
        "query": "해산물 빼고 고기 먹고 싶은데 매운 건 싫어. 1만 1천 원 이하",
        "region": "서울",
    }
    result = client.post("/api/recommend", json=request).json
    assert result["budget"] == 11000
    assert "해산물" in result["analysis"]["excluded_ingredients"]
    assert "매운맛" in result["analysis"]["excluded_flavors"]
    order, = result["results"]
    assert order["total_price"] == 11000
    assert {line["name"] for line in order["menus"]} == {"삼겹살", "공깃밥"}
    capped = client.post("/api/recommend", json={**request, "budget": 9000}).json
    assert capped["budget"] == 9000
    assert not capped["results"]
    assert [item["status"] for item in capped["unavailable"]] == ["budget", "budget"]


@pytest.mark.parametrize("query", [
    "해산물 없는 매운 고기 최대 15000",
    "매운 고기, 해산물 말고 1만 5천 원 이내",
    "해산물 들어간 음식은 싫어. 매운 고기 예산은 15000원",
    "매운 고기 15000 원 내로. 해산물 빼고",
])
def test_common_exclusion_and_budget_phrasings(query):
    taste = analyze_taste(query)
    assert set(taste.preferred) == {"매운맛", "고기"}
    assert taste.excluded == ("해산물",)
    assert taste.literal == ""
    assert taste.budget == 15000


@pytest.mark.parametrize("query", [
    "매운 거 말고 고기",
    "고기는 먹고 싶은데 매운 거 싫어",
])
def test_colloquial_spicy_exclusion(query):
    taste = analyze_taste(query)
    assert taste.preferred == ("고기",)
    assert taste.excluded == ("매운맛",)
    assert not taste.literal


@pytest.mark.parametrize(("query", "name"), [
    ("김치볶음밥", "(인기 메뉴) 김치볶음밥"),
    ("고추짬뽕밥", "고추짬뽕밥(보통)"),
    ("피자가 먹고 싶어", "콤비네이션 피자"),
    ("라멘이 먹고 싶어요", "돈코츠 라멘"),
])
def test_direct_menu_match_preserves_names_containing_known_parts(query, name):
    rating = MenuMatcher(analyze_taste(query), broad=False).rate(name, "한식")
    assert rating[2] is True


def test_multi_ingredient_exclusion_and_core_menu_rules():
    taste = analyze_taste("새우랑 오징어 빼고 매운 고기")
    matcher = MenuMatcher(taste, broad=False)
    assert matcher.rate("매운 새우삼겹살", "한식") is None
    assert matcher.rate("오징어제육볶음", "한식") is None
    assert matcher.rate("당면 추가(제육x)", "한식")[2] is False
    assert matcher.rate("매운 제육 토핑", "한식")[2] is False
    assert matcher.rate("매운 삼겹살", "한식")[2] is True
    budget_matcher = MenuMatcher(analyze_taste("1만 원 이하"), broad=True)
    assert not budget_matcher.rate("1.5인분 대접밥", "한식")[2]
    assert budget_matcher.rate("김치볶음밥 + 콜라", "한식")[2]


@pytest.mark.parametrize(("query", "budget"), [
    ("천 원 미만", 999), ("만 원 정도로 먹을 수 있는 음식", 10000),
    ("1만 5천 원 이하 삼겹살", 15000), ("15,000원 이내 삼겹살", 15000),
])
def test_korean_budget_forms(client, query, budget):
    result = client.post("/api/recommend", json={"query": query}).json
    assert result["analysis"]["budget"] == result["budget"] == budget
    assert all(order["total_price"] <= budget for order in result["results"])
    if budget == 10000:
        assert result["results"]


@pytest.mark.parametrize(("sort", "sort_key"), [
    ("total_price", lambda order: (order["total_price"], order["excess_price"], -order["relevance_score"])),
    ("minimum_order", lambda order: (order["minimum_order"], order["excess_price"], -order["relevance_score"])),
    ("excess_price", lambda order: (order["excess_price"], -order["relevance_score"], order["total_price"])),
    ("relevance", lambda order: (-order["relevance_score"], order["excess_price"], order["total_price"])),
])
def test_scores_prices_and_sorting_are_deterministic(client, sort, sort_key):
    request = {"query": "해산물 빼고 고기 먹고 싶은데 매운 건 싫어", "sort": sort}
    response = client.post("/api/recommend", json=request).json
    orders = response["results"]
    assert {order["restaurant_id"] for order in orders} == {"first", "second", "unknown"}
    assert orders == sorted(orders, key=sort_key)
    assert client.post("/api/recommend", json=request).json == response
    for order in orders:
        assert order["total_price"] >= order["minimum_order"]
        assert order["excess_price"] == order["total_price"] - order["minimum_order"]
        assert sum(line["subtotal"] for line in order["menus"]) == order["total_price"]
        assert all(line["menu_id"].startswith(order["restaurant_id"] + ":") for line in order["menus"])
        assert all(1 <= line["quantity"] <= 3 for line in order["menus"])
        assert all(line["unit_price"] * line["quantity"] == line["subtotal"] for line in order["menus"])


def test_actual_snapshot_retains_menu_references(tmp_path):
    client = create_app(accounts_database=tmp_path / "accounts.sqlite3").test_client()
    listing = client.get("/api/restaurants").json
    assert listing["total"] == 63718
    assert 0 < len(listing["restaurants"]) < listing["total"]
    result = client.post("/api/recommend", json={"query": "제육볶음", "region": "부산"}).json
    assert result["results"]
    for order in result["results"]:
        assert order["restaurant"]["region"] == "부산"
        detail = client.get(f"/api/restaurants/{order['restaurant_id']}").json["restaurant"]
        prices = {menu["menu_id"]: menu["lowest"] for menu in detail["menus"]}
        assert all(prices[line["menu_id"]] == line["unit_price"] for line in order["menus"])
