from dataclasses import replace
import re

from import_catalog import REGIONS, REGION_ALIASES
from recommend_combinations import best_order, valid_order_price
from services.database_service import restaurant_summary
from services.food_preferences import matched_choices
from services.semantic_search import closest_intent, embedding, similar_menus
from services.taste_analysis import MenuMatcher, analyze_taste, normalize


SORT_KEYS = {
    "recommended": lambda result: (-result["match_score"], result["total_price"], result["excess_price"]),
    "total_price": lambda result: (result["total_price"], result["excess_price"], -result["relevance_score"]),
    "minimum_order": lambda result: (result["minimum_order"], result["excess_price"], -result["relevance_score"]),
    "excess_price": lambda result: (result["excess_price"], -result["relevance_score"], result["total_price"]),
    "relevance": lambda result: (-result["relevance_score"], result["excess_price"], result["total_price"]),
}

REGION_WORD = re.compile(
    r"(?<![가-힣])(" + "|".join((*REGION_ALIASES, *REGIONS))
    + r")(?:특별자치도|특별자치시|특별시|광역시|도|시)?(?:에서(?:는)?|\s*지역(?:에서|의)?|의|(?=\s|$))"
)
PRICE_REQUESTS = {
    "minimum_order": re.compile(r"(?:배달\s*)?(?:최소\s*주문(?:\s*금액)?|최소\s*금액)(?:이|이?\s*제일)?\s*(?:낮은|낮게|싼|적은|낮은\s*순)"),
    "total_price": re.compile(r"가성비(?:\s*(?:좋은|좋게|좋고|있는|위주로|좋\s*은\s*곳))?|(?:배달\s*)?최저가(?:로|순)?|(?:가격이?\s*)?저렴(?:한|하게)|최대한\s*싸게|제일\s*(?:싸게|싼)|싼\s*(?:곳|순)|가장\s*(?:저렴한|싼)"),
}
CONVERSATION = re.compile(r"싶|땡|당기|당겨|당긴|생각|추천|기분|(?:는|은|할|운|올)\s*날|먹을|먹기|끼니|한\s*끼|는데|해장|충전")
CONTEXT_WORDS = re.compile(r"정도로|느낌|기분|쭉|땀날|하루|늘어나는|말아|친구|퇴근|운동|뭔가|먹을\s*만한|먹기\s*좋|부담|아침|점심|저녁|더워|죽겠다|과음|술\s*마신|때문에|절실|나눠|식후|식사[는를]?\s*했|밥[은을]?\s*먹|커피[랑와]\s*먹")
ANY_MEAL = re.compile(r"(?:아무거나|뭐\s*먹(?:지|을까)|뭘\s*먹(?:지|을까)|뭐든지|메뉴\s*골라\s*줘)")
SINGLE_MAIN = re.compile(r"한\s*(?:줄|판|그릇)(?![가-힣])")
MULTIPACK = re.compile(
    r"(?:[2-9]\d*|[1-9]\d+)\s*(?:줄|판|그릇|인분)|1\s*\+\s*1|꼬마김밥\s*[2-9]\d*\s*개|"
    r"[가-힣]+[1-9]\d*[\s+/·,]+[가-힣]+[1-9]\d*"
)


def search_context(query):
    place = REGION_WORD.search(query)
    region = REGION_ALIASES.get(place[1], place[1]) if place else None
    if place:
        query = query[:place.start()] + " " + query[place.end():]
    price_sort = None
    for key, pattern in PRICE_REQUESTS.items():
        query, count = pattern.subn(" ", query)
        if count and price_sort is None:
            price_sort = key
    return query.strip(), region, price_sort


def menu_is_orderable(menu):
    return valid_order_price(menu["label"], menu["price"], menu["lowest"])


def recommend(catalog, query, region=None, category=None, budget=None, sort=None, choices=None):
    food_query, named_region, price_sort = search_context(query)
    region = named_region or region
    sort = sort or price_sort or "recommended"
    stores = catalog.restaurants(region, category)
    taste = analyze_taste(ANY_MEAL.sub(" ", food_query))
    single_main = bool(SINGLE_MAIN.search(food_query))
    cap = min((value for value in (budget, taste.budget) if value is not None), default=None)
    broad = cap is not None or bool(taste.excluded or taste.excluded_literals or price_sort or named_region or ANY_MEAL.search(food_query))
    related = {}
    context = taste.literal
    if taste.literal:
        names = {menu["label"] for store in stores for menu in store["menus"]}
        known_phrases = tuple(normalize(term) for term in (taste.literal, *taste.direct_phrases) if term)
        if not any(any(term in normalize(name) for term in known_phrases) for name in names):
            if taste.preferred and CONTEXT_WORDS.search(taste.literal):
                taste = replace(taste, literal="")
            else:
                inferred = closest_intent(taste.literal)
                if inferred and inferred not in taste.excluded:
                    taste = replace(taste, preferred=tuple(dict.fromkeys((*taste.preferred, inferred))), literal="")
                elif CONVERSATION.search(food_query) or len(taste.literal.split()) > 1:
                    related = similar_menus(taste.literal, names)
    matcher = MenuMatcher(taste, broad, related)
    query_vector = embedding(" ".join((*taste.preferred, context)).strip() or food_query)
    name_terms = [normalize(food_query)] if food_query else []
    if taste.literal and not taste.preferred:
        name_terms.append(normalize(taste.literal))

    results, unavailable = [], []
    for store in stores:
        selected, matched = {}, []
        profile_hits = {}
        for menu in store["menus"]:
            rating = matcher.rate(menu["label"], store["category"])
            if rating is None:
                continue
            score, tags, core = rating
            if single_main and core and MULTIPACK.search(menu["label"]):
                continue
            if core:
                matched.append(menu)
            if menu_is_orderable(menu) and (cap is None or menu["lowest"] <= cap):
                selected[menu["menu_id"]] = (menu, score, tags, core)
                if choices and core:
                    hits = matched_choices(choices, menu["label"], store["category"])
                    if hits:
                        profile_hits[menu["menu_id"]] = hits

        name = normalize(store["name"])
        if not matched and not any(term in name for term in name_terms):
            continue
        minimum = store["minimum"]
        summary = restaurant_summary(store, matched if matched else None)
        prefer_profile = bool(profile_hits) and not matcher.total_weight
        core_ids = {menu_id for menu_id, (_, _, _, core) in selected.items()
                    if core and (not prefer_profile or menu_id in profile_hits)}
        order = best_order(
            [(menu_id, menu["lowest"], score + len(profile_hits.get(menu_id, ())), menu_id in core_ids)
             for menu_id, (menu, score, _, _) in selected.items()],
            minimum, cap, single_main=single_main,
        )
        if order is None:
            if minimum is None:
                status = "minimum_unknown"
            elif cap is not None and (minimum > cap or (matched and all(
                menu["lowest"] is not None and menu["lowest"] > cap for menu in matched
            ))):
                status = "budget"
            elif not matched:
                status = "name_match"
            elif not any(menu_is_orderable(menu) for menu in matched):
                status = "price_unknown"
            else:
                status = "no_combination"
            unavailable.append({"restaurant": summary, "status": status})
            continue

        total, _, quantities = order
        lines = []
        for menu_id in sorted(quantities, key=lambda item: (item not in core_ids, selected[item][0]["position"])):
            menu, score, tags, _ = selected[menu_id]
            core = menu_id in core_ids
            quantity = quantities[menu_id]
            lines.append({
                "menu_id": menu_id, "name": menu["label"], "unit_price": menu["lowest"],
                "quantity": quantity, "subtotal": menu["lowest"] * quantity, "is_preferred": core,
                "relevance_score": score, "matched_preferences": tags,
                "reason": menu_reason(tags, core),
            })
        core_lines = [line for line in lines if line["is_preferred"]]
        profile_matches = list(dict.fromkeys(hit for line in core_lines for hit in profile_hits.get(line["menu_id"], ())))
        main = max(core_lines, key=lambda line: line["relevance_score"])
        match_score = max(round(0.8 * line["relevance_score"] + 20 * max(0, float(
            query_vector @ embedding(line["name"])
        )), 2) for line in core_lines)
        results.append({
            "restaurant_id": store["id"], "restaurant_name": store["name"], "restaurant": summary,
            "minimum_order": minimum, "total_price": total, "excess_price": total - minimum,
            "relevance_score": sum(line["relevance_score"] for line in lines),
            "match_score": match_score + min(3, len(profile_matches)) * 3,
            "matched_choices": profile_matches, "menus": lines,
            "reason": f"{main['name']} 포함 · {main['reason']}",
        })

    results.sort(key=SORT_KEYS[sort])
    return {
        "success": True, "mode": "local",
        "notice": "메뉴명과 분류를 바탕으로 조건을 적용했어요. 표기에 없는 재료는 가게에 확인해 주세요.",
        "budget": cap, "region": region, "sort": sort, "analysis": taste.as_dict(),
        "results": results, "unavailable": unavailable,
    }


def menu_reason(tags, core):
    if not core:
        return "최소 주문금액을 맞추는 추가 메뉴입니다."
    if tags:
        return f"메뉴명과 분류의 {', '.join(tags)} 단서를 반영했어요."
    return "입력한 주문 조건에 맞는 메뉴입니다."
