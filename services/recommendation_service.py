from recommend_combinations import best_order, valid_order_price
from services.database_service import restaurant_summary
from services.taste_analysis import MenuMatcher, analyze_taste, normalize


SORT_KEYS = {
    "total_price": lambda result: (result["total_price"], result["excess_price"], -result["relevance_score"]),
    "minimum_order": lambda result: (result["minimum_order"], result["excess_price"], -result["relevance_score"]),
    "excess_price": lambda result: (result["excess_price"], -result["relevance_score"], result["total_price"]),
    "relevance": lambda result: (-result["relevance_score"], result["excess_price"], result["total_price"]),
}


def menu_is_orderable(menu):
    return valid_order_price(menu["label"], menu["price"], menu["lowest"])


def recommend(catalog, query, region=None, category=None, budget=None, sort="excess_price"):
    stores = catalog.restaurants(region, category)
    taste = analyze_taste(query)
    cap = min((value for value in (budget, taste.budget) if value is not None), default=None)
    broad = cap is not None or bool(taste.excluded or taste.excluded_literals)
    matcher = MenuMatcher(taste, broad)
    name_terms = [normalize(query)]
    if taste.literal and not taste.preferred:
        name_terms.append(normalize(taste.literal))

    results, unavailable = [], []
    for store in stores:
        selected, matched = {}, []
        for menu in store["menus"]:
            rating = matcher.rate(menu["label"], store["category"])
            if rating is None:
                continue
            score, tags, core = rating
            if core:
                matched.append(menu)
            if menu_is_orderable(menu) and (cap is None or menu["lowest"] <= cap):
                selected[menu["menu_id"]] = (menu, score, tags, core)

        name = normalize(store["name"])
        if not matched and not any(term in name for term in name_terms):
            continue
        minimum = store["minimum"]
        summary = restaurant_summary(store, matched if matched else None)
        order = best_order(
            [(menu_id, menu["lowest"], score, core) for menu_id, (menu, score, _, core) in selected.items()],
            minimum, cap,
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

        total, relevance, quantities = order
        lines = []
        for menu_id in sorted(quantities, key=lambda item: (not selected[item][3], selected[item][0]["position"])):
            menu, score, tags, core = selected[menu_id]
            quantity = quantities[menu_id]
            lines.append({
                "menu_id": menu_id, "name": menu["label"], "unit_price": menu["lowest"],
                "quantity": quantity, "subtotal": menu["lowest"] * quantity, "is_preferred": core,
                "relevance_score": score, "matched_preferences": tags,
                "reason": menu_reason(tags, core),
            })
        main = next(line for line in lines if line["is_preferred"])
        results.append({
            "restaurant_id": store["id"], "restaurant_name": store["name"], "restaurant": summary,
            "minimum_order": minimum, "total_price": total, "excess_price": total - minimum,
            "relevance_score": relevance, "menus": lines,
            "reason": f"{main['name']} 포함 · {main['reason']}",
        })

    results.sort(key=SORT_KEYS[sort])
    return {
        "success": True, "mode": "local",
        "notice": "메뉴명과 분류를 바탕으로 조건을 적용했어요. 표기에 없는 재료는 가게에 확인해 주세요.",
        "budget": cap, "analysis": taste.as_dict(), "results": results, "unavailable": unavailable,
    }


def menu_reason(tags, core):
    if not core:
        return "최소 주문금액을 맞추는 추가 메뉴입니다."
    if tags:
        return f"메뉴명과 분류의 {', '.join(tags)} 단서를 반영했어요."
    return "입력한 주문 조건에 맞는 메뉴입니다."
