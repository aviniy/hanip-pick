"""큰 카탈로그에서 메뉴 상세와 주문 조합을 계산할 가게를 고른다."""
import heapq
import re

from import_catalog import DEFAULT_MINIMUM_WON, VERIFIED_MINIMUM
from services.database_service import STORE_FROM, store_filters, where_clause
from services.food_preferences import AROMAS, FLAVORS
from services.semantic_search import closest_intent
from services.taste_analysis import FOOD_TAGS, analyze_taste, normalize, suggestion_pattern


SMALL_CATALOG = 545
CANDIDATE_LIMIT = 96


def tag_pattern(tag):
    words = FOOD_TAGS[tag].menu_words.split()
    for other in FOOD_TAGS.values():
        if tag in other.related:
            words.extend(other.menu_words.split())
    return re.compile("|".join(map(re.escape, dict.fromkeys(words))))


TAG_PATTERNS = {tag: tag_pattern(tag) for tag in FOOD_TAGS}


def match_ranker(query, taste, choices, preference, suggested):
    if suggested:
        patterns = tuple(map(suggestion_pattern, suggested))

        def rank_suggestion(name, cuisine, labels):
            menu = normalize(labels or "")
            for index, pattern in enumerate(patterns):
                if pattern.search(menu):
                    return 3, (index,)
            return 0, (len(patterns),)

        return rank_suggestion

    home = query is None
    profile = analyze_taste(preference) if home and preference else taste
    direct = tuple(dict.fromkeys(normalize(p) for p in (*profile.direct_phrases, profile.literal) if p))
    name_terms = set(direct)
    if query:
        name_terms.add(normalize(query))
    tags = list(profile.preferred)
    if profile.literal and (inferred := closest_intent(profile.literal)) and inferred not in profile.excluded:
        tags.append(inferred)
    aromas, cuisines = [], set()
    if home and choices:
        cuisines.update(choices.get("cuisine", ()))
        tags.extend(FLAVORS[choice] for choice in choices.get("flavor", ()))
        aromas = [AROMAS[choice] for choice in choices.get("aroma", ())]
    patterns = [(tag, TAG_PATTERNS[tag]) for tag in dict.fromkeys(tags)]
    words = tuple(normalize(word) for word in profile.literal.split() if len(word) >= 2)
    if not (direct or name_terms or patterns or aromas or cuisines or words):
        return None

    def rank(name, cuisine, labels):
        # NUL은 공백 정규화 후에도 남아서 서로 다른 메뉴명의 경계를 보존한다.
        menu = "\0" + normalize(labels or "") + "\0"
        name = normalize(name)
        name_hit = any(term in name for term in name_terms)
        literal_hit = any(term in menu for term in direct)
        exact_dish = any(f"\0{term}\0" in menu for term in direct)
        coverage = sum(tag == cuisine or pattern.search(menu) is not None for tag, pattern in patterns)
        coverage += sum(any(term in menu for term in group) for group in aromas)
        coverage += int(cuisine in cuisines)
        overlap = sum(term in menu for term in words)
        evidence = (name in name_terms, exact_dish, literal_hit, name_hit, coverage, overlap)
        # 가격순에서도 일부 취향만 맞는 저가 가게가 희귀 메뉴나 복합 조건을 앞서지 않게 한다.
        all_tags = coverage > 0 and coverage >= len(profile.preferred)
        if name_hit or literal_hit or (home and coverage) or (all_tags and not words):
            strength = 3
        elif coverage:
            strength = 2
        else:
            strength = int(bool(overlap))
        return strength, tuple(-int(value) for value in evidence)

    return rank


def candidate_stores(catalog, region, category, query, taste, sort, cap, choices, preference, verified_only, suggested=(), *, district=None):
    """지역·분류·배달 조건에 맞는 전체 가게에서 후보를 고른 뒤 그 가게의 메뉴를 모두 로드한다."""
    with catalog.connect() as db:
        large = db.execute("SELECT 1 FROM stores LIMIT 1 OFFSET ?", (SMALL_CATALOG,)).fetchone()
        limit = CANDIDATE_LIMIT if large else SMALL_CATALOG
        conditions, values = store_filters(region, category, None, district)
        if verified_only:
            conditions.append(VERIFIED_MINIMUM)
        where = where_clause(conditions)
        scoped = db.execute("SELECT s.id" + STORE_FROM + where + " LIMIT ?", [*values, limit + 1]).fetchall()
        if len(scoped) <= limit:
            return catalog.restaurants(store_ids=[row[0] for row in scoped]), False

        match = match_ranker(query, taste, choices, preference, suggested)
        menu_text = "(SELECT group_concat(m.label, char(0)) FROM menus m WHERE m.store_id = s.id)" if match else "NULL"
        joins = STORE_FROM
        if db.execute("SELECT 1 FROM sqlite_master WHERE name = 'store_menu_stats' AND type = 'table'").fetchone():
            joins += " LEFT JOIN store_menu_stats p ON p.store_id = s.id"
            price = "p.lowest_won"
        else:
            price = "(SELECT MIN(m.lowest_won) FROM menus m WHERE m.store_id = s.id)"
        rows = db.execute(f"""
            SELECT s.id, s.name, c.name, s.minimum_order_won, s.source_position, {price},
                   d.store_id IS NOT NULL, {menu_text}
            {joins}
            {where}
        """, values)

        def ranked():
            for store_id, name, cuisine, minimum, position, lowest, delivery, labels in rows:
                minimum = minimum if minimum is not None else DEFAULT_MINIMUM_WON
                floor = max(minimum, lowest or 0)
                strength, text_rank = match(name, cuisine, labels) if match else (0, ())
                if sort in ("total_price", "minimum_order"):
                    price_rank = minimum if sort == "minimum_order" else floor
                    rank = (price_rank, text_rank)
                else:
                    rank = (text_rank,)
                yield (-strength, cap is not None and floor > cap, *rank, not delivery, floor, position, store_id)

        best = heapq.nsmallest(CANDIDATE_LIMIT, ranked())
    return catalog.restaurants(store_ids=[row[-1] for row in best]), True
