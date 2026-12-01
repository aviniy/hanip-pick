import pytest

from app import create_app
from services.recommendation_service import search_context
from services.semantic_search import similar_menus
from services.taste_analysis import MenuMatcher, analyze_taste


@pytest.fixture
def client(tmp_path):
    return create_app(accounts_database=tmp_path / "accounts.sqlite3").test_client()


@pytest.mark.parametrize(("query", "tag"), [
    ("날이 추워서 몸 좀 녹이고 싶다", "국물"),
    ("밥 굶어서 배가 너무 고파", "든든한식사"),
    ("입이 심심해서 당 충전하고 싶어", "단맛"),
    ("속이 편한 음식 먹고 싶어", "담백한맛"),
])
def test_conversational_requests_match_local_menus(client, query, tag):
    data = client.post("/api/recommend", json={"query": query, "region": "부산"}).get_json()
    assert data["results"]
    for order in data["results"]:
        assert order["restaurant"]["region"] == "부산"
        assert any(tag in line["matched_preferences"] for line in order["menus"] if line["is_preferred"])


def test_delivery_totals_obey_natural_language_region_budget_and_sort(client):
    data = client.post("/api/recommend", json={
        "query": "부산에서 가성비 좋은 단백한 한식이 땡긴다. 1만 5천 원 이하",
        "region": "서울",
    }).get_json()
    assert (data["region"], data["sort"], data["budget"]) == ("부산", "total_price", 15000)
    totals = [order["total_price"] for order in data["results"]]
    assert totals and totals == sorted(totals)
    assert any("국밥" in m["name"] for order in data["results"] for m in order["menus"] if m["is_preferred"])
    for order in data["results"]:
        assert order["restaurant"]["region"] == "부산"
        assert order["minimum_order"] <= order["total_price"] <= data["budget"]
        assert sum(line["subtotal"] for line in order["menus"]) == order["total_price"]


def test_saved_region_applies_to_api_and_can_be_overridden(client):
    token = client.get("/api/account").json["csrf_token"]
    response = client.post("/api/account/signup", json={
        "username": "region_test", "password": "test-only-password", "region": "서울",
    }, headers={"X-CSRF-Token": token})
    assert response.status_code == 201
    for payload, expected in [({}, "서울"), ({"region": None}, None), ({"region": "부산"}, "부산")]:
        data = client.post("/api/recommend", json={"query": "매운 음식 땡긴다", **payload}).json
        assert data["region"] == expected and data["results"]
        if expected:
            assert {r["restaurant"]["region"] for r in data["results"]} == {expected}


def test_semantic_menu_neighbors_and_exclusions():
    neighbors = similar_menus("봉골레 스파게티", ["봉골레 파스타", "순댓국", "새우 봉골레 파스타"])
    taste = analyze_taste("봉골레 스파게티 먹고 싶어. 새우 빼고")
    matcher = MenuMatcher(taste, False, neighbors)
    assert matcher.rate("봉골레 파스타", "양식")[2]
    assert not matcher.rate("순댓국", "한식")[2]
    assert matcher.rate("새우 봉골레 파스타", "양식") is None
    assert "매운맛" in analyze_taste("매운 거는 못 먹어").excluded
    assert "기름진맛" in analyze_taste("기름진 건 피하고 싶어").excluded
    assert not MenuMatcher(analyze_taste("담백한 한식"), False).rate("얼큰 돼지국밥", "한식")[2]
    assert search_context("대구탕 먹고 싶어")[1] is None


def test_saved_tastes_rank_home_and_leave_explicit_search_alone(client):
    choices = {"aroma": ["마늘향"], "flavor": ["매콤한 맛"]}
    queries = ["싼거", "뭐 먹지", "매운 거는 못 먹어. 돈까스 추천"]
    guest = {q: client.post("/api/recommend", json={"region": "부산", "query": q}).json for q in queries}
    token = client.get("/api/account").json["csrf_token"]
    assert client.post("/api/account/signup", headers={"X-CSRF-Token": token}, json={
        "username": "aroma_test", "password": "test-only-password", "choices": choices, "region": "부산",
        "preference": "돈까스",
    }).status_code == 201
    feed = client.get("/api/feed")
    assert feed.cache_control.no_store and "Cookie" in feed.vary
    data = feed.json
    assert data["view"] == "feed" and data["region"] == "부산"
    assert data["results"][0]["matched_choices"]
    assert any("마늘향" in z["matched_choices"] for z in data["results"])
    scores = [r["match_score"] for r in data["results"]]
    assert scores == sorted(scores, reverse=True) and scores[0] > scores[-1]
    assert all(client.post("/api/recommend", json={"query": q}).json == guest[q] for q in queries)
    assert all(guest[q]["results"] for q in queries)
    assert all(not r["matched_choices"] for q in queries for r in guest[q]["results"])
    token = client.get("/api/account").json["csrf_token"]
    assert client.put("/api/account/preferences", headers={"X-CSRF-Token": token}, json={
        "region": "충북", "choices": {}, "preference": "김치찌개",
    }).status_code == 200
    edited = client.get("/api/feed", query_string={"category": "한식"}).json
    assert edited["region"] == "충북"
    assert edited["results"][0]["matched_choices"]
    assert all(r["restaurant"]["category"] == "한식" for r in edited["results"])
    client.post("/api/account/logout", json={}, headers={"X-CSRF-Token": token})
    public = client.get("/api/feed", query_string={"region": "충북"}).json
    assert all(not r["matched_choices"] for r in public["results"] + public["unavailable"])
