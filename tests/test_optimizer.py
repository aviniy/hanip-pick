from itertools import product
from random import Random

import pytest

from recommend_combinations import MAX_QUANTITY, best_budget_meals, best_order, combinations_by_menu, valid_order_price


def objective(items, quantities):
    total = sum(price * count for (_, price, _, _), count in zip(items, quantities))
    score = sum(score for (_, _, score, _), count in zip(items, quantities) if count)
    return total, -score, sum(quantities), sum(max(0, count - 1) for count in quantities)


def exhaustive(items, minimum, budget):
    valid = []
    for quantities in product(range(MAX_QUANTITY + 1), repeat=len(items)):
        if not any(core and count for (_, _, _, core), count in zip(items, quantities)):
            continue
        rank = objective(items, quantities)
        if rank[0] >= minimum and (budget is None or rank[0] <= budget):
            valid.append(rank)
    return min(valid, default=None)


def test_dynamic_programming_matches_exhaustive_search():
    random = Random(37)
    for _ in range(200):
        items = [
            (str(index), random.randint(1, 17) * 100, random.randint(0, 100), random.random() < 0.4)
            for index in range(random.randint(1, 5))
        ]
        minimum = random.randint(4, 50) * 100
        budget = random.choice([None, random.randint(4, 60) * 100])
        expected = exhaustive(items, minimum, budget)
        result = best_order(items, minimum, budget)
        if expected is None:
            assert result is None
        else:
            total, score, order = result
            quantities = [order.get(item[0], 0) for item in items]
            assert max(quantities) <= MAX_QUANTITY
            assert expected == objective(items, quantities)
            assert (total, -score) == expected[:2]


def test_price_takes_precedence_then_score_count_and_repetition():
    items = [
        ("a", 5000, 70, True), ("b", 5000, 80, True), ("c", 10000, 100, True),
        ("d", 11000, 100, True), ("e", 5000, 0, False),
    ]
    assert best_order(items, 10000) == (10000, 150, {"a": 1, "b": 1})
    assert best_order([("a", 5000, 80, True), ("b", 10000, 80, True)], 10000)[2] == {"b": 1}
    assert best_order([("a", 5000, 80, True), ("b", 5000, 0, False)], 10000)[2] == {"a": 1, "b": 1}
    assert best_order([("a", 3000, 97, True)], 10000) is None
    assert best_order(items, None) is None
    assert best_order(items, 10000, 9999) is None


def test_group_price_floor_preserves_score_and_quantity_ties():
    items = [('a', 4000, 70, True), ('b', 5000, 30, True), ('c', 5000, 80, True),
             ('d', 5000, 90, True), ('e', 5000, 95, True), ('side', 1000, 100, False)]
    assert best_order(items, 10000, people=6) == (27000, 335, {'a': 3, 'c': 1, 'd': 1, 'e': 1})
    assert best_order(items, 10000, 26999, people=6) is None


def test_group_budget_prefers_complete_balanced_meals():
    items = [('cheap', 5000, 95, True), ('expensive', 15000, 95, True), ('regular', 10000, 70, True),
             ('side', 10000, 100, False)]
    assert best_budget_meals(items, 15000, 20000, 2) == (20000, 70, {'regular': 2})
    assert best_budget_meals(items, 20001, 20000, 2) is None
    assert best_budget_meals([items[2]], 10000, 1000000, 4) is None


def test_group_budget_matches_exhaustive_search():
    random = Random(113)
    for _ in range(180):
        items = [(i, random.randint(1, 8) * 100, random.randint(-2, 3), random.random() < 0.75)
                 for i in range(random.randint(1, 6))]
        people = random.randint(1, 6)
        minimum, budget = random.randint(1, 20) * 100, random.randint(5, 45) * 100

        def rank(counts):
            total, negative_score, _, _ = objective(items, counts)
            squares = sum(row[1] ** 2 * n for row, n in zip(items, counts))
            return -total, squares, negative_score, -sum(n > 0 for n in counts)

        quantities = [range(MAX_QUANTITY + 1) if core else (0,) for _, _, _, core in items]
        ranks = (rank(counts) for counts in product(*quantities) if sum(counts) == people)
        expected = min((value for value in ranks if minimum <= -value[0] <= budget), default=None)
        result = best_budget_meals(items, minimum, budget, people)
        if expected is None:
            assert result is None
        else:
            total, score, order = result
            counts = [order.get(i, 0) for i, *_ in items]
            assert sum(counts) == people
            assert max(counts) <= MAX_QUANTITY
            assert rank(counts) == expected
            assert (total, score) == (-expected[0], -expected[2])


@pytest.mark.parametrize(("label", "text", "price", "expected"), [
    ("삼겹살", "8,000원", 8000, True),
    ("삼겹살", "8,000~10,000원", 8000, False),
    ("공깃밥", None, None, False),
    ("리뷰 이벤트 참여", "1원", 1, False),
    ("쭈꾸미볶음 세트", "100원", 100, False),
    ("펩시 - 리뷰", "700원", 700, False),
    ("[리뷰하면 할인] 단호박샐러드", "300원", 300, False),
    ("(15,000원 이상 주문 시 가능) 개별 포장", "1,000원", 1000, False),
    ("순두부찌개 (품절)", "9,000원", 9000, False),
    ("개별 포장 (구이 2개 이상 주문 시 개당)", "1,000원", 1000, False),
    ("제육볶음 리뷰 이벤트 없는 메뉴입니다", "8,000원", 8000, True),
])
def test_order_price_validation(label, text, price, expected):
    assert valid_order_price(label, text, price) is expected


def test_static_catalog_builder_supports_missing_minimum():
    assert combinations_by_menu([{"label": "공깃밥", "price": "1,000원", "lowest": 1000}], None) == {}
