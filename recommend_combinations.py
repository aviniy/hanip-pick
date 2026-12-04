"""Find menu combinations for a minimum order or a group meal budget."""
from functools import reduce
from math import gcd
import re


CONDITIONAL_ITEM = re.compile(r"리뷰(?:이벤트|참여|작성|서비스|약속)(?!없)|공지글|주문시\)")
CONDITIONAL_ORDER = re.compile(
    r"리뷰(?:\)|\]|맛보기|필수|남겨|써주|요청)|-리뷰(?:$|[)\]])|[1-5]점리뷰|"
    r"리뷰(?:하면|작성시|필요)|(?:추가|단독)주문(?:불가|시)|주문당\d|"
    r"[\d,]+(?:원|개|인분)이상주문시|(?:메인|본메뉴)(?:메뉴)?(?:와)?(?:함께|주문시)|"
    r"구매시증정|품절|판매중단|판매종료"
)
MAX_QUANTITY = 3


def valid_order_price(label, price_text, amount):
    label = re.sub(r"\s+", "", label)
    # 스냅샷의 1~100원 항목에는 이벤트와 옵션이 섞여 단독 주문 가격으로 사용하지 않는다.
    return (type(amount) is int and amount > 100 and price_text == f"{amount:,}원"
            and not CONDITIONAL_ITEM.search(label) and not CONDITIONAL_ORDER.search(label))


def combinations_by_menu(menus, minimum):
    """Return (total, quantity, additions) for each eligible menu index."""
    if not minimum:
        return {}
    eligible = []
    for index, menu in enumerate(menus):
        price = menu["lowest"]
        if valid_order_price(menu["label"], menu["price"], price):
            eligible.append((index, price))
    if not eligible:
        return {}

    scale = reduce(gcd, (price for _, price in eligible))
    fill_items = {}
    for index, price in eligible:
        fill_items.setdefault(price // scale, index)

    # The main item costs at least the cheapest price. Repeating the
    # cheapest item can therefore fill any gap in less than minimum won.
    limit = (minimum - 1) // scale
    fills = [(cost, index) for cost, index in fill_items.items() if cost <= limit]
    counts = [None] * (limit + 1)
    last_item = [None] * (limit + 1)
    counts[0] = 0
    for subtotal in range(1, limit + 1):
        for cost, index in fills:
            remainder = subtotal - cost
            if remainder < 0 or counts[remainder] is None:
                continue
            quantity = counts[remainder] + 1
            if counts[subtotal] is None or quantity < counts[subtotal]:
                counts[subtotal] = quantity
                last_item[subtotal] = (index, cost)

    next_reachable = [None] * (limit + 1)
    next_total = None
    for subtotal in range(limit, -1, -1):
        if counts[subtotal] is not None:
            next_total = subtotal
        next_reachable[subtotal] = next_total

    by_price = {}
    for _, price in eligible:
        if price in by_price:
            continue
        needed = max(0, (minimum - price + scale - 1) // scale)
        subtotal = next_reachable[needed]
        total = price + subtotal * scale
        quantity = 1 + counts[subtotal]
        additions = {}
        while subtotal:
            index, cost = last_item[subtotal]
            additions[index] = additions.get(index, 0) + 1
            subtotal -= cost
        by_price[price] = (total, quantity, list(additions.items()))
    return {index: by_price[price] for index, price in eligible}


def best_order(items, minimum, budget=None, *, single_main=False, people=1):
    """items의 (메뉴 ID, 가격, 점수, 핵심 메뉴 여부)로 단일 가게의 주문을 계산한다."""
    if minimum is None or (budget is not None and budget < minimum):
        return None
    items = sorted(items, key=lambda item: (not item[3], item[1], item[0]))
    if not items or not items[0][3]:
        return None

    # 인원수만큼 가장 저렴한 핵심 메뉴를 담아 최소금액을 넘기면 최저 합계가 이미 정해진다.
    # 동가 메뉴는 모두 남겨 아래에서 기존 점수와 반복 수 기준으로 동률을 결정한다.
    remaining, core_floor = people, 0
    for _, price, _, core in items:
        if not core:
            break
        take = min(remaining, 1 if single_main else MAX_QUANTITY)
        core_floor += price * take
        remaining -= take
        if not remaining:
            if budget is not None and core_floor > budget:
                return None
            if core_floor >= minimum:
                items = [item for item in items if item[3] and item[1] <= price]
                budget = core_floor
            break
    if remaining:
        return None

    # 처음 최소 금액에 도달하는 주문은 직전 합계 + 가장 비싼 메뉴 이하이다.
    limit = minimum - 1 + people * max(item[1] for item in items)
    if budget is not None:
        limit = min(limit, budget)

    # 상태당 (점수의 음수, 수량, 반복 수, 주문 경로)를 보관한다.
    # 같은 합계와 핵심 메뉴 여부에서는 이후 가능한 선택이 같으므로 최선만 남긴다.
    states = {(0, 0): (0, 0, 0, None)}
    best = None
    best_key = None
    for menu_id, price, score, core in items:
        if price > limit:
            continue
        next_states = states.copy()
        for (subtotal, main_count), (negative_score, count, repeats, path) in states.items():
            if single_main and core and main_count:
                continue
            max_quantity = 1 if single_main and core else MAX_QUANTITY
            for quantity in range(1, max_quantity + 1):
                total = subtotal + price * quantity
                if total > limit:
                    break
                rank = (negative_score - score, count + quantity, repeats + quantity - 1)
                mains = min(people, main_count + quantity) if core else main_count
                if mains == people and total >= minimum:
                    key = (total, *rank)
                    if best_key is None or key < best_key:
                        best_key = key
                        best = (menu_id, quantity, path)
                        limit = total
                    break
                state = (total, mains)
                previous = next_states.get(state)
                if previous is None or rank < previous[:3]:
                    next_states[state] = (*rank, (menu_id, quantity, path))
        states = next_states

    if best_key is None:
        return None
    quantities = {}
    while best is not None:
        menu_id, quantity, best = best
        quantities[menu_id] = quantity
    return best_key[0], -best_key[1], quantities


def best_budget_meals(items, minimum, budget, people):
    """인원당 주메뉴 하나로 예산에 가장 가까운 주문을 찾는다."""
    if minimum is None or budget is None or budget < minimum or people < 1:
        return None
    meals = sorted((price, -score, menu_id) for menu_id, price, score, core in items if core and price <= budget)
    if len(meals) * MAX_QUANTITY < people:
        return None
    cheapest = sum(meals[i // MAX_QUANTITY][0] for i in range(people))
    highest = sum(meals[-1 - i // MAX_QUANTITY][0] for i in range(people))
    if cheapest > budget or highest < minimum:
        return None
    if highest <= budget:
        cutoff = meals[-1 - (people - 1) // MAX_QUANTITY][0]
        meals = [meal for meal in meals if meal[0] >= cutoff]

    # 각 사람이 무조건 내는 최저 단가를 빼고, 가격 차이의 공약수를 단위로 사용한다.
    base = meals[0][0]
    scale = reduce(gcd, (price - base for price, _, _ in meals), 0) or 1
    limit = (min(highest, budget) - people * base) // scale
    mask = (1 << (limit + 1)) - 1
    costs = [(price - base) // scale for price, _, _ in meals]

    # reachable[n]의 t번째 비트는 주메뉴 n개의 합계 t가 가능하다는 뜻이다.
    # 메뉴별로 뒤에 오는 메뉴의 상태도 보관하여 목표 합계를 완성할 수 있는 경로만 비교한다.
    reachable = [1] + [0] * people
    suffixes = []
    for cost in reversed(costs):
        suffixes.append(reachable.copy())
        for count in range(people, 0, -1):
            for quantity in range(1, min(MAX_QUANTITY, count) + 1):
                addition = cost * quantity
                if addition > limit:
                    break
                reachable[count] |= (reachable[count - quantity] << addition) & mask
    target = reachable[people].bit_length() - 1
    total = people * base + scale * target
    if target < 0 or total < minimum:
        return None

    # 최종 합계와 인원이 같으면 제곱합이 작을수록 개인별 금액의 편차가 작다.
    # 점수는 best_order처럼 서로 다른 메뉴마다 한 번씩 합산한다.
    states = {(0, 0): (0, 0, 0, ())}
    for (_, neg_score, menu_id), cost, suffix in zip(meals, costs, reversed(suffixes)):
        next_states = {}
        for (count, subtotal), (squares, score, variety, path) in states.items():
            for quantity in range(min(MAX_QUANTITY, people - count) + 1):
                amount = subtotal + quantity * cost
                if amount > target:
                    break
                used = count + quantity
                if not (suffix[people - used] >> (target - amount)) & 1:
                    continue
                key = (used, amount)
                rank = (squares + quantity * cost * cost,
                        score + (neg_score if quantity else 0),
                        variety - bool(quantity))
                previous = next_states.get(key)
                if previous is None or rank < previous[:3]:
                    order = path + ((menu_id, quantity),) if quantity else path
                    next_states[key] = (*rank, order)
        states = next_states
    _, neg_score, _, path = states[people, target]
    return total, -neg_score, dict(path)
