from services.taste_analysis import menu_tags, normalize


CUISINES = ("한식", "중식", "일식", "양식", "분식", "아시안")
FLAVORS = {"매콤한 맛": "매운맛", "담백한 맛": "담백한맛", "달콤한 맛": "단맛", "새콤한 맛": "새콤한맛", "짭짤한 맛": "짠맛"}
AROMAS = {
    "불향": ("불향", "불맛", "숯불", "직화", "훈연"),
    "마늘향": ("마늘", "갈릭", "알리오올리오"),
    "허브향": ("허브", "바질", "로즈마리", "딜소스", "페스토"),
    "들깨향": ("들깨", "들기름"),
    "트러플향": ("트러플", "송로버섯"),
}
CHOICE_OPTIONS = {"cuisine": CUISINES, "flavor": tuple(FLAVORS), "aroma": tuple(AROMAS)}


def matched_choices(choices, label, category):
    name = normalize(label)
    tags = menu_tags(name, category)
    matches = [category] if category in choices.get("cuisine", ()) else []
    matches.extend(flavor for flavor in choices.get("flavor", ()) if FLAVORS[flavor] in tags)
    matches.extend(aroma for aroma in choices.get("aroma", ()) if any(word in name for word in AROMAS[aroma]))
    return matches
