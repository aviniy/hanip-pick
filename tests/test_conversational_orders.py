import re

import pytest

from app import create_app


CASES = [
    ("해장", "부산", r"국밥|해장국|곰탕|설렁탕|순[대댓]국|콩나물국|북엇국|황태국|갈비탕|육개장|어묵탕|짬뽕|[김치된장순두부부대]찌개", (
        "어제 과음했더니 해장이 절실함 ㅠㅠ", "숙취 때문에 속 풀리는 거 없을까요?",
        "해장 메뉴 ㅊㅊ", "술 마신 담날 속 풀 만한 거",
    )),
    ("김밥", "대전", r"김밥", (
        "김밥 한 줄 먹을까 하는데", "김밥 좀 골라주시겠어요?",
        "점메추! 김밥 ㄱㄱ", "오늘은 김밥으로 때울래",
    )),
    ("후식", "인천", r"케이[크킥]|쿠키|와플|크로플|빙수|아이스크림|휘낭시에|마카롱|스콘|티라미수|브라우니|타르트|푸딩|허니브레드|초콜릿|도넛", (
        "밥은 먹었고 디저트 배는 따로 있지 ㅋㅋ", "식후에 먹을 달달한 후식 있을까요",
        "커피랑 먹을 디저트 ㅊㅊ", "식사는 했어. 후식으로 달달한 거 하나만",
    )),
    ("냉면", "세종", r"냉면|냉모밀|막국수|냉소바|냉국수|냉우동|콩국수|메밀소바|밀면", (
        "더워 죽겠다 냉면 좀", "냉면 한 그릇 부탁드려요",
        "냉면 땡김 ㅋㅋ", "점심은 냉면으로 갈래",
    )),
    ("새우제외", "제주", r"볶음밥", (
        "볶음밥 먹을 건데 새우는 빼줘", "새우 못 먹는데 볶음밥 있을까요?",
        "새우 ㄴㄴ 볶음밥 ㄱㄱ", "볶음밥 주세요. 쉬림프는 안 먹어요",
    )),
    ("안매운돈까스", "부산", r"돈[까가][스츠]|돈카[츠스]|로스카츠|히레카츠", (
        "맵찔이라 돈까스 안 매운 걸로", "매운맛 빼고 돈가스 추천해 주세요",
        "돈까스 먹고픈데 매운 건 ㄴㄴ", "매운 거 못 먹거든요. 돈카츠 부탁해요",
    )),
    ("버거예산", "서울", r"버거", (
        "버거 만오천 원 안으로 골라줘", "햄버거 15,000원 넘지 않는 걸로 부탁해요",
        "버거 1.5만원 컷 가능?", "버거 먹고 싶은데 예산은 만 오천 원이야",
    )),
    ("피자", "충북", r"피자", (
        "친구들이랑 피자 한 판 시키려구", "피자 나눠 먹을 만한 걸로 추천 부탁해요",
        "저메추 피자 ㄱ?", "피자 시킬 건데 뭐가 괜찮을까",
    )),
]
EXCLUDED = {"새우제외": ("새우", "excluded_ingredients", r"새우|[쉬슈]림프|에비|대하"),
            "안매운돈까스": ("매운맛", "excluded_flavors", r"매운|불닭|매콤|마라|청양|불돈|디진다|땡초|얼큰")}
KRISPY_KREME_DONUTS = {
    "해피마롱 스노우맨", "오리지널 글레이즈드", "스트로베리 아이스드 스프링클",
    "말차홀릭", "초코홀릭", "로투스 비스코프",
}


def ingredient_text(label):
    return label.replace("(새우 없음)", "").replace("안매운", "순한")


@pytest.mark.parametrize(("intent", "region", "food", "queries"), CASES)
def test_colloquial_orders_in_the_catalog(tmp_path, intent, region, food, queries):
    client = create_app(accounts_database=tmp_path / "accounts.sqlite3").test_client()
    for query in queries:
        data = client.post("/api/recommend", json={"query": query, "region": region}).get_json()
        orders = data["results"]
        assert orders, query
        for order in orders[:3]:
            mains = [m for m in order["menus"] if m["is_preferred"]]
            assert mains and all(
                re.search(food, m["name"].replace(" ", ""))
                or (intent == "후식" and order["restaurant_name"].startswith("크리스피크림도넛")
                    and m["name"] in KRISPY_KREME_DONUTS)
                for m in mains
            ), query
            assert not any(re.search("냉면육수|피자네소금빵|스프라이트|도시락김", m["name"].replace(" ", "")) for m in mains), query
            if any(word in query for word in ("한 줄", "한 판", "한 그릇")):
                assert sum(m["quantity"] for m in mains) == 1, query
                assert all("참치2 야채2" not in m["name"] for m in mains), query
        for order in orders:
            assert order["restaurant"]["region"] == region, query
            assert order["minimum_order"] <= order["total_price"] == sum(m["quantity"] * m["unit_price"] for m in order["menus"]), query
            if intent in EXCLUDED:
                tag, field, pattern = EXCLUDED[intent]
                assert tag in data["analysis"][field], query
                assert not any(re.search(pattern, ingredient_text(m["name"])) for m in order["menus"]), query
            if intent == "버거예산":
                assert order["total_price"] <= data["budget"] == 15000, query


def test_no_unrelated_substitute_and_multiple_exclusions(tmp_path):
    client = create_app(accounts_database=tmp_path / "accounts.sqlite3").test_client()
    for query in ("노트북 충전기 추천해줘", "버거 500원 이하"):
        assert not client.post("/api/recommend", json={"region": "서울", "query": query}).json["results"]
    data = client.post("/api/recommend", json={"region": "제주", "query": "새우랑 오징어 둘 다 못 먹어. 볶음밥 추천"}).json
    assert set(data["analysis"]["excluded_ingredients"]) == {"새우", "오징어"}
    assert data["results"]
    for order in data["results"]:
        assert not any(re.search("새우|쉬림프|오징어|한치|진미채", ingredient_text(line["name"])) for line in order["menus"])


def test_chungbuk_cheap_orders_use_totals_and_include_food(tmp_path):
    client = create_app(accounts_database=tmp_path / "accounts.sqlite3").test_client()
    for query in ("싼거", "싼 거 뭐 있어?", "가격 싼걸로", "가성비 괜찮은거", "싸게 먹고 싶어",
                  "저렴한 거 없나요?", "돈 별로 없는데 한 끼 추천해줘", "싸고 맛있는 거"):
        data = client.post("/api/recommend", json={"region": "충북", "query": query}).json
        assert data["sort"] == "total_price" and not data["analysis"]["preferred_menus"], query
        orders = data["results"]
        totals = [o["total_price"] for o in orders]
        assert totals and totals == sorted(totals), query
        for order in orders:
            assert order["restaurant"]["region"] == "충북"
            assert order["minimum_order"] <= order["total_price"] == sum(m["subtotal"] for m in order["menus"])
        stew = next(o for o in orders if o["restaurant_name"] == "찌개대장")
        assert any("찌개" in m["name"] for m in stew["menus"] if m["is_preferred"])

    pizza = client.post("/api/recommend", json={"region": "충북", "query": "피자 싼거"}).json
    assert pizza["results"] and pizza["sort"] == "total_price"
    for order in pizza["results"]:
        assert all("피자" in m["name"] for m in order["menus"] if m["is_preferred"])
    for query in ("비싼거", "싼거 말고 피자"):
        assert client.post("/api/recommend", json={"region": "충북", "query": query}).json["sort"] == "recommended"


def test_chungbuk_jjajang_listings_use_published_menu_prices(tmp_path):
    client = create_app(accounts_database=tmp_path / "accounts.sqlite3").test_client()

    def search(query, region="충북"):
        return client.post("/api/recommend", json={"query": query, "region": region}).json

    data = search("짜장면 싼거")
    published = [order for order in data["results"] if order["restaurant_id"].startswith("chungbuk-goodprice-")]
    assert len(published) == 25
    totals = [order["total_price"] for order in published]
    assert totals == sorted(totals)
    assert min(order["menus"][0]["unit_price"] for order in published) == 4000
    for order in published:
        store = order["restaurant"]
        assert store["region"] == "충북" and store["category"] == "중식"
        assert store["minimum"] == 10000 and store["minimum_source"] == "default" and store["delivery"] is None
        detail = client.get(f"/api/restaurants/{store['id']}").json["restaurant"]
        prices = {item["menu_id"]: item["lowest"] for item in detail["menus"]}
        assert all(prices[line["menu_id"]] == line["unit_price"] for line in order["menus"])
        assert sum(line["unit_price"] * line["quantity"] for line in order["menus"]) == order["total_price"] >= store["minimum"]
    expected = {order["restaurant_id"] for order in published}
    for query in ("자장면", "짜장", "자장면 파는 곳", "짜장면집 있어?", "충북에 짜장면 가게가 하나도 없노"):
        data = search(query, "서울" if "충북" in query else "충북")
        assert data["region"] == "충북"
        assert expected <= {order["restaurant_id"] for order in data["results"]}, query
    variants = search("삼선짜장")["results"]
    assert [o["restaurant_name"] for o in variants if o["restaurant_id"] in expected] == ["야상회"]
    rice = search("짜장밥")
    assert not expected.intersection(e["restaurant"]["id"] for e in (*rice["results"], *rice["unavailable"]))
    capped = search("짜장면 5천원 이하")
    assert all(order["total_price"] <= 5000 for order in capped["results"])
    assert {entry["restaurant"]["id"] for entry in capped["unavailable"] if entry["status"] == "budget"} >= expected
