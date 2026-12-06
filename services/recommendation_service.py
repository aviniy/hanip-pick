from dataclasses import replace
from functools import lru_cache
import re

from import_catalog import REGIONS, REGION_ALIASES
from recommend_combinations import best_budget_meals, best_order, valid_order_price
from services.catalog_search import candidate_stores
from services.database_service import restaurant_summary
from services.food_preferences import matched_choices
from services.semantic_search import closest_intent, embedding, similar_menus
from services.taste_analysis import AMOUNT, BUDGET, FOOD_TAGS, LABELED_BUDGET, MAX_BUDGET, MenuMatcher, analyze_taste, menu_tags, money_amount, normalize


SORT_KEYS = {
    "recommended": lambda result: (-result["match_score"], result["total_price"], result["excess_price"]),
    "total_price": lambda result: (result["total_price"], result["excess_price"], -result["relevance_score"]),
    "minimum_order": lambda result: (result["minimum_order"], result["excess_price"], -result["relevance_score"]),
    "excess_price": lambda result: (result["excess_price"], -result["relevance_score"], result["total_price"]),
    "relevance": lambda result: (-result["relevance_score"], result["excess_price"], result["total_price"]),
}

REGION_WORD = re.compile(
    r"(?<![가-힣])(" + "|".join((*REGION_ALIASES, *REGIONS))
    + r")(?:특별자치도|특별자치시|특별시|광역시|도|시)?(?:에서(?:는)?|에(?:는)?(?=\s|$)|\s*지역(?:에서|의)?|의|(?=\s|$))"
)
PRICE_REQUESTS = {
    "minimum_order": re.compile(r"(?:배달\s*)?(?:최소\s*주문(?:\s*금액)?|최소\s*금액)(?:이|이?\s*제일)?\s*(?:낮은|낮게|싼|적은|낮은\s*순)"),
    "total_price": re.compile(
        r"가성비(?:\s*(?:좋은|좋게|좋고|괜찮은|있는|위주로)(?:\s*(?:걸로|거|곳))?)?|(?:배달\s*)?최저가(?:로|순)?|"
        r"돈(?:이)?\s*(?:별로\s*)?없(?:는데|어서)|"
        r"(?<![가-힣])(?:가격[이은]?\s*)?(?:(?:제일|가장|최대한|좀)\s*)?"
        r"(?:값?싼(?=\s|$|[?!.,~ㅋㅎ]|거|걸|것|순|곳)|싸게|싸고\s*맛있는|저렴(?:하게|한|이))"
        r"(?:\s*(?:걸로|거로|거|걸|것|곳|순))?"
    ),
}
PRICE_QUESTION = re.compile(r"(?:뭐|뭘)\s*(?:있(?:어(?:요)?|지|을까(?:요)?)|먹을까(?:요)?)|한\s*끼")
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
        query = re.sub(rf"(?:{pattern.pattern})\s*(?:말고|말구|빼고|제외)", " ", query)
        query, count = pattern.subn(" ", query)
        if count and price_sort is None:
            price_sort = key
    if price_sort:
        query = PRICE_QUESTION.sub(" ", query)
    return query.strip(), region, price_sort


def menu_is_orderable(menu):
    return valid_order_price(menu["label"], menu["price"], menu["lowest"])


PARTY = re.compile(r"(?<![가-힣\d])(?:(?:친구(?:랑|와)|우리)\s*)?(?:(둘|셋|넷)(?:이서|이)|([한두세네]|\d+)\s*(?:명|인|사람)(?:이서|이랑|이|용)?)(?=$|[\s,.!?])")
AMOUNT_END = r"(?:\s*(?P<rule>미만|이하|이내|까지|안으로|정도))?(?:(?:짜리(?:로)?|이면|면|으로|로)(?![가-힣]))?"
PER_PERSON = re.compile(
    rf"(?:1?\s*인당|한\s*(?:명|사람)당|각자|각각)\s*(?:예산[은는]?\s*)?"
    rf"(?P<amount>{AMOUNT})(?![\d천백십만,.])(?:\s*원)?(?:\s*씩)?" + AMOUNT_END
)
EACH_AMOUNT = re.compile(rf"(?<![가-힣\d])(?P<amount>{AMOUNT})\s*원씩" + AMOUNT_END)
GROUP_MEAL_TERMS = {"밥", "한끼", "끼니", "식사", "아침", "점심", "저녁", "점심식사", "저녁식사"}


def group_request(query):
    per_person = PER_PERSON.search(query) or EACH_AMOUNT.search(query)
    per_budget = None
    if per_person:
        per_budget = max(0, int(money_amount(per_person["amount"])) - (per_person["rule"] == "미만"))
        query = query[:per_person.start()] + " " + query[per_person.end():]
    party = PARTY.search(query)
    people = 1
    if party:
        word = party[1] or party[2]
        people = int(word) if word.isdecimal() else {"한": 1, "두": 2, "둘": 2, "세": 3, "셋": 3, "네": 4, "넷": 4}[word]
        if not 1 <= people <= 6:
            raise ValueError("함께 먹을 인원은 1~6명으로 입력해 주세요.")
        query = query[:party.start()] + " " + query[party.end():]
    return query.strip(), people, per_budget


@lru_cache(maxsize=32768)
def dish_group(label, category):
    name = normalize(label)
    tags = menu_tags(name, category)
    dishes = [tag for tag in tags if FOOD_TAGS[tag].field == "menus"]
    if not dishes:
        return label
    if len(dishes) == 1:
        return dishes[0]
    # '수육국밥 + 공기밥'에서 본메뉴의 끝말인 국밥을 고른다.
    main = re.sub(r"\[[^\]]*\]|\([^)]*\)", "", name).split("+", 1)[0] or name
    def prominence(tag):
        ends = [main.rfind(word) + len(word) for word in FOOD_TAGS[tag].menu_words.split() if word in main]
        return (max(ends, default=-1), tags[tag], tag)

    dish = max(dishes, key=prominence)
    return next((parent for parent in FOOD_TAGS[dish].related if FOOD_TAGS[parent].field == "menus"), dish)


def recommend(catalog, query, region=None, category=None, budget=None, sort=None, *, choices=None, preference="",
              passes=(), repeat_dishes=(), verified_only=False, suggest_menus=None, district=None,
              party_size=None, per_person_budget=None, excluded_ingredients=()):
    home = query is None
    food_query, named_region, price_sort = search_context(query or "")
    food_query, people, per_budget = group_request(food_query)
    people = party_size if party_size is not None else people
    per_budget = min((amount for amount in (per_budget, per_person_budget) if amount is not None), default=None)
    if named_region and named_region != region:
        district = None
    region = named_region or region
    sort = sort or price_sort or "recommended"
    taste = analyze_taste(ANY_MEAL.sub(" ", food_query))
    if excluded_ingredients:
        taste = replace(taste, excluded=tuple(dict.fromkeys((*taste.excluded, *excluded_ingredients))))
    if people > 1 and normalize(taste.literal) in GROUP_MEAL_TERMS:
        taste = replace(taste, literal="", direct_phrases=())
    single_main = bool(SINGLE_MAIN.search(food_query))
    group_cap = min(MAX_BUDGET, per_budget * people) if per_budget is not None else None
    cap = min((value for value in (budget, taste.budget, group_cap) if value is not None), default=None)
    target_group_budget = people > 1 and cap is not None and sort == "recommended"
    suggested = ()
    ai_status = None
    if not home and suggest_menus is not None:
        model_query = LABELED_BUDGET.sub(" ", BUDGET.sub(" ", food_query))
        model_query = " ".join(model_query.split()) or query
        if excluded_ingredients:
            model_query += ". " + ", ".join(excluded_ingredients) + " 제외"
        suggestions = suggest_menus(model_query)
        ai_status = "unavailable" if suggestions is None else "checked"
        explicit_dish = any(FOOD_TAGS[tag].field == "menus" for tag in taste.preferred)
        if suggestions and not explicit_dish:
            direct = tuple(dict.fromkeys(normalize(term) for term in (taste.literal, *taste.direct_phrases) if term))
            if not direct or not catalog.has_named_item(direct, region, category, verified_only, district):
                ai_status = "applied"
                suggested = suggestions
                taste = replace(taste, literal="", direct_phrases=())
    catalog_query = None if home else food_query
    if people > 1 and not (taste.literal or taste.preferred):
        catalog_query = ""
    stores, selection_limited = candidate_stores(
        catalog, region, category, catalog_query, taste, sort, cap, choices, preference, verified_only, suggested,
        district=district,
    )
    broad = home or people > 1 or cap is not None or bool(taste.excluded or taste.excluded_literals or price_sort or named_region or ANY_MEAL.search(food_query))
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
    matcher = MenuMatcher(taste, broad, related, suggested=suggested)
    ranking_text = " ".join((*taste.preferred, *suggested, context)).strip()
    if not ranking_text and people == 1:
        ranking_text = food_query
    query_vector = embedding(ranking_text) if ranking_text else None
    saved_menu = MenuMatcher(analyze_taste(preference), False) if home and preference else None
    name_terms = [normalize(food_query)] if food_query and not suggested else []
    if taste.literal and not taste.preferred:
        name_terms.append(normalize(taste.literal))

    passed_names = {normalize(dish) for dish in passes}
    ordered_names = {normalize(dish) for dish in repeat_dishes}
    matched_suggestions = set()
    results, unavailable = [], []
    for store in stores:
        selected, matched = {}, []
        allowed_previews = [] if excluded_ingredients else None
        profile_hits = {}
        for menu in store["menus"]:
            if home and ordered_names and normalize(dish_group(menu["label"], store["category"])) in ordered_names:
                continue
            if home and passes and (normalize(menu["label"]) in passed_names or
                    not passes.isdisjoint(menu_tags(normalize(menu["label"]), store["category"]))):
                continue
            rating = matcher.rate(menu["label"], store["category"])
            if rating is None:
                continue
            if allowed_previews is not None:
                allowed_previews.append(menu)
            score, tags, core = rating
            if people > 1 and core and not matcher.group_serving(menu["label"], store["category"]):
                score, tags, core = 0, (), False
            if single_main and core and MULTIPACK.search(menu["label"]):
                continue
            if core:
                matched.append(menu)
                if suggested:
                    matched_suggestions.add(tags[-1])
                if home:
                    hits = matched_choices(choices or {}, menu["label"], store["category"])
                    if saved_menu and (saved := saved_menu.rate(menu["label"], store["category"])) and saved[2]:
                        hits.extend(tag for tag in saved[1] if tag not in hits)
                    if hits:
                        profile_hits[menu["menu_id"]] = hits
            if menu_is_orderable(menu) and (cap is None or menu["lowest"] <= cap):
                selected[menu["menu_id"]] = (menu, score, tags, core)

        name = normalize(store["name"])
        if not matched and (allowed_previews == [] or not any(term in name for term in name_terms)):
            continue
        minimum = store["minimum"]
        if profile_hits:
            matched.sort(key=lambda m: len(profile_hits.get(m["menu_id"], ())), reverse=True)
        summary = restaurant_summary(store, matched or allowed_previews)
        best_profile_score = max((len(profile_hits[i]) for i in selected if i in profile_hits), default=0)
        core_ids = {menu_id for menu_id, (_, _, _, core) in selected.items()
                    if core and len(profile_hits.get(menu_id, ())) == best_profile_score}
        items = [(menu_id, menu["lowest"], score + len(profile_hits.get(menu_id, ())), menu_id in core_ids)
                 for menu_id, (menu, score, _, _) in selected.items()]
        order = best_budget_meals(items, minimum, cap, people) if target_group_budget else None
        if order is None:
            order = best_order(items, minimum, cap, single_main=single_main and people == 1, people=people)
        if order is None:
            if people > 1:
                continue
            if cap is not None and (minimum > cap or (matched and all(
                menu["lowest"] is not None and menu["lowest"] > cap for menu in matched
            ))):
                status = "budget"
            elif not matched:
                status = "name_match"
            elif not any(menu_is_orderable(menu) for menu in matched):
                status = "price_unknown"
            else:
                status = "no_combination"
            entry = {"restaurant": summary, "status": status,
                     "matched_menu_price": min((m["lowest"] for m in matched if m["lowest"]), default=None)}
            if home:
                entry["matched_choices"] = profile_hits.get(matched[0]["menu_id"], []) if matched else []
            unavailable.append(entry)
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
                "reason": " · ".join(profile_hits[menu_id]) if core and menu_id in profile_hits else menu_reason(tags, core),
            })
        core_lines = [line for line in lines if line["is_preferred"]]
        profile_matches = list(dict.fromkeys(hit for line in core_lines for hit in profile_hits.get(line["menu_id"], ())))
        main = max(core_lines, key=lambda line: line["relevance_score"])
        match_score = best_profile_score
        if query_vector is not None:
            match_score = max(round(0.8 * line["relevance_score"] + 20 * max(0, float(
                query_vector @ embedding(line["name"])
            )), 2) for line in core_lines)
        results.append({
            "restaurant_id": store["id"], "restaurant_name": store["name"], "restaurant": summary,
            "minimum_order": minimum, "total_price": total, "excess_price": total - minimum,
            "per_person": (total + people - 1) // people,
            "relevance_score": sum(line["relevance_score"] for line in lines),
            "match_score": match_score,
            "matched_choices": profile_matches, "menus": lines,
            "reason": f"{main['name']} 포함 · {main['reason']}",
        })

    if people > 1 and sort == "recommended":
        def group_rank(order):
            portions = sum(line["quantity"] for line in order["menus"])
            total = order["total_price"]
            if target_group_budget:
                meals = [line for line in order["menus"] if line["is_preferred"]]
                meal_count = sum(line["quantity"] for line in meals)
                meal_total = sum(line["subtotal"] for line in meals)
                price_spread = sum(line["quantity"] * (people * line["unit_price"] - cap) ** 2 for line in meals)
                return (meal_count - people, cap - meal_total, portions - people, price_spread,
                        -order["match_score"], -len(meals), order["excess_price"])
            return (-order["match_score"], portions - people, total, order["excess_price"])

        results.sort(key=group_rank)
    else:
        results.sort(key=SORT_KEYS[sort])
    if home:
        unavailable.sort(key=lambda entry: -len(entry["matched_choices"]))
    elif sort == "total_price":
        unavailable.sort(key=lambda entry: entry["matched_menu_price"] or float("inf"))
    analysis = taste.as_dict()
    analysis["preferred_menus"].extend(name for name in suggested if name in matched_suggestions)
    return {
        "success": True, "mode": "local", "view": "feed" if home else "search",
        **({"ai_status": ai_status} if ai_status else {}),
        "notice": "메뉴명과 분류를 바탕으로 조건을 적용했어요. 표기에 없는 재료는 가게에 확인해 주세요.",
        "budget": cap, "people": people, "per_person_budget": per_budget, "region": region, "sort": sort, "analysis": analysis,
        **({"district": district} if district else {}),
        "results": results, "unavailable": unavailable, "selection_limited": selection_limited,
    }


def menu_reason(tags, core):
    if not core:
        return "최소 주문금액을 맞추는 추가 메뉴입니다."
    if tags:
        return f"메뉴명과 분류의 {', '.join(tags)} 단서를 반영했어요."
    return "최소 주문 조합에 포함된 핵심 메뉴입니다."
