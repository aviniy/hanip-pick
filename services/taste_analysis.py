"""분류 사전과 메뉴 이름으로 한국어 음식 취향을 분석한다."""
from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache
import re
import unicodedata


MAX_BUDGET = 1_000_000


@dataclass(frozen=True)
class FoodTag:
    field: str
    aliases: str
    menu_words: str
    related: tuple[str, ...] = ()


# 검색 표현과 실제 메뉴 표기를 따로 관리한다. related는 이름에서 추론하는 상위 분류다.
FOOD_TAGS = {
    "고기": FoodTag("categories", "고기 육류", "고기 육류"),
    "돼지고기": FoodTag("ingredients", "돼지고기 돼지 돈육 돼지고깃살",
                     "돼지 돈육 돈등심 돈목살 가브리살 항정살 갈매기살 등뼈", ("고기",)),
    "소고기": FoodTag("ingredients", "소고기 쇠고기 한우 우육 소고깃살",
                   "소고기 쇠고기 한우 우육 우삼겹 차돌박이 차돌 소갈비 소곱창 사골 우설 비프", ("고기",)),
    "닭고기": FoodTag("ingredients", "닭 닭고기 계육", "닭고기 계육 닭다리 닭날개 닭가슴살 닭똥집 닭갈비 닭볶음탕 닭도리탕 삼계탕 닭강정 통닭", ("고기",)),
    "양고기": FoodTag("ingredients", "양고기 양갈비 양꼬치", "양고기 양고깃살 양갈비 양꼬치 램스테이크", ("고기",)),
    "오리고기": FoodTag("ingredients", "오리고기 훈제오리", "오리고기 훈제오리 오리불고기 오리주물럭", ("고기",)),
    "해산물": FoodTag("ingredients", "해산물 해물 수산물 어패류",
                   "해산물 해물 수산물 어패류 해장해물 해물육수 아귀 아구 아귀찜 꼬막 멍게 전복 해삼 해파리 날치알 어묵 오뎅 크래미 어채"),
    "생선": FoodTag("ingredients", "생선 물고기",
                  "생선 고등어 삼치 꽁치 동태 명태 가자미 연어 광어 도미 참치 멸치 갈치 대구살 가쓰오 황태 명란 진미채 젓갈",
                  ("해산물",)),
    "새우": FoodTag("ingredients", "새우 세우 쉬림프 슈림프", "새우 쉬림프 슈림프 에비후라이 에비동 대하", ("해산물",)),
    "오징어": FoodTag("ingredients", "오징어", "오징어 진미채 한치", ("해산물",)),
    "조개": FoodTag("ingredients", "조개 조개류 패류 굴", "조개 홍합 바지락 백합 꼬막 가리비 석화 생굴 굴전 굴국 굴구이 굴짬뽕 새조개 대합", ("해산물",)),
    "게": FoodTag("ingredients", "꽃게 게살 게장", "대게 꽃게 킹크랩 게살 게장 크랩", ("해산물",)),
    "문어": FoodTag("ingredients", "문어", "문어 타코야끼", ("해산물",)),
    "낙지": FoodTag("ingredients", "낙지", "낙지 쭈꾸미 주꾸미 쭈삼", ("해산물",)),
    "계란": FoodTag("ingredients", "계란 달걀 에그", "계란 달걀 에그 타마고 오믈렛 메추리알"),
    "유제품": FoodTag("ingredients", "유제품", "유제품"),
    "우유": FoodTag("ingredients", "우유 밀크", "우유 밀크 라테 라떼", ("유제품",)),
    "치즈": FoodTag("ingredients", "치즈", "치즈 모짜렐라 모차렐라 체다", ("유제품",)),
    "땅콩": FoodTag("ingredients", "땅콩", "땅콩 피넛"),
    "버섯": FoodTag("ingredients", "버섯", "버섯 표고 팽이 새송이 느타리 송이 트러플"),
    "채소": FoodTag("ingredients", "채소 야채", "채소 야채 베지 브로콜리 양배추"),
    "두부": FoodTag("ingredients", "두부", "두부"),
    "매운맛": FoodTag("flavors", "매운맛 매운 맵게 맵고 매콤 매콤한 매콤하게 매콤하고 화끈한 얼얼한 얼얼하고 자극적인",
                    "매운맛 매운 매콤 화끈 청양 불닭 불닭발 매운탕 매콤함 맵닭 핵불닭 땡초 매콤달콤 고추장 불짬뽕"),
    "얼큰한맛": FoodTag("flavors", "얼큰 얼큰한 얼큰하게 칼칼 칼칼한",
                     "얼큰 칼칼", ("매운맛",)),
    "순한맛": FoodTag("flavors", "순한맛 순한 맵기없음",
                    "순한맛 순한 안매운 맵지않은 매운맛없음 매운맛제외 안맵 맵기없음 백짬뽕 하얀짬뽕"),
    "기름진맛": FoodTag("flavors", "기름진 기름지게 느끼한 느끼 기름진맛",
                     "기름진 느끼한 트리플치즈 버터크림", ()),
    "담백한맛": FoodTag("flavors", "담백한 담백 담백하게 단백한 단백하게 슴슴한 심심한 담백하고",
                     "담백 맑은 슴슴 백숙 연두부"),
    "시원한음식": FoodTag("categories", "차가운 시원한메뉴", "냉면 냉모밀 냉소바 물회 냉국수 콩국수 냉우동 빙수"),
    "가벼운식사": FoodTag("categories", "가벼운식사 다이어트식", "샐러드 포케 포키 두부면 월남쌈 단백질볼"),
    "단백질식사": FoodTag("categories", "고단백 단백질 단백질식단 단백질많은 단백질위주", "닭가슴살 닭안심 연두부 두부구이 소고기구이 연어구이 계란찜 달걀찜"),
    "간편식": FoodTag("categories", "간편식 간편한한끼", "김밥 도시락 주먹밥 유부초밥 샌드위치 토스트 버거"),
    "나눔메뉴": FoodTag("categories", "여럿이먹을", "족발 보쌈 전골 피자 한마리 패밀리 모둠구이 모듬구이"),
    "부드러운음식": FoodTag("categories", "부드러운음식", "전복죽 야채죽 소고기죽 단호박죽 닭죽 순두부 연두부 계란찜 달걀찜"),
    "든든한식사": FoodTag("categories", "든든한식사 푸짐한식사", "국밥 덮밥 비빔밥 정식 백반 도시락 돈까스 볶음밥"),
    "바삭한음식": FoodTag("categories", "바삭한 바삭바삭한 겉바속촉", "바삭 후라이드 돈까스 돈가스 튀김 가라아게 크리스피"),
    "단맛": FoodTag("flavors", "단맛 달달한 달달 달콤한 달게 단음식", "달달 달콤 스위트 단짠 허니"),
    "짠맛": FoodTag("flavors", "짠맛 짠음식 짜게 짭짤한", "짭짤 단짠"),
    "새콤한맛": FoodTag("flavors", "새콤한 새콤 상큼한 신맛", "새콤 상큼 새콤달콤"),
    "구이": FoodTag("cooking_methods", "구이 구운 굽는 구워먹는", "구이 숯불 직화 그릴 바베큐 바비큐 스테이크 통구이"),
    "튀김": FoodTag("cooking_methods", "튀김 튀긴", "튀김 후라이드 프라이드 꿔바로우 탕수육"),
    "볶음": FoodTag("cooking_methods", "볶음 볶은 볶아낸", "볶음 볶은"),
    "찜": FoodTag("cooking_methods", "찜 찐음식 쪄낸", "찜 갈비찜 김치찜 계란찜 달걀찜 해물찜 두부찜 코다리찜 아귀찜 아구찜"),
    "국물": FoodTag("categories", "국물 국물요리 국물있는음식 국물있는 탕요리 뜨끈한국물",
                   "국물 찌개 전골 어묵탕 삼계탕 곰탕 설렁탕 감자탕 매운탕 갈비탕 해장국 만둣국 미역국 된장국 무국 수프 스프",
                   ()),
    "면": FoodTag("categories", "면 면요리 면류", "파스타 스파게티 라멘 우육면 막국수 쫄면 라면 우동 냉면 국수 누들"),
    "샐러드": FoodTag("categories", "샐러드 셀러드", "샐러드 셀러드 콥샐러드"),
    "한식": FoodTag("categories", "한식 한국음식", "한식"),
    "일식": FoodTag("categories", "일식 일본음식", "일식"),
    "중식": FoodTag("categories", "중식 중식당 중국집 중국음식 중화요리", "중식"),
    "양식": FoodTag("categories", "양식 서양음식", "양식"),
    "분식": FoodTag("categories", "분식", "분식"),
    "디저트": FoodTag("categories", "디저트 후식", "디저트 마카롱 티라미수 케이크 쿠키 푸딩 젤라또"),
    "삼겹살": FoodTag("menus", "삼겹살 삼겹", "삼겹살 삼겹 대패삼겹 오겹살 오겹", ("돼지고기",)),
    "우삼겹": FoodTag("menus", "우삼겹", "우삼겹", ("소고기",)),
    "목살": FoodTag("menus", "목살", "목살", ("돼지고기",)),
    "제육볶음": FoodTag("menus", "제육볶음 제육", "제육볶음 제육 고추장제육", ("돼지고기", "매운맛", "볶음")),
    "간장제육": FoodTag("menus", "간장제육", "간장제육 순한제육", ("돼지고기", "제육볶음", "순한맛")),
    "갈비": FoodTag("menus", "갈비", "갈비 갈비살 갈빗살", ("고기",)),
    "소갈비": FoodTag("menus", "소갈비", "소갈비 한우갈비 우대갈비 갈비탕", ("소고기", "갈비")),
    "돼지갈비": FoodTag("menus", "돼지갈비", "돼지갈비 돈갈비", ("돼지고기", "갈비")),
    "불고기": FoodTag("menus", "불고기", "불고기", ("고기",)),
    "소불고기": FoodTag("menus", "소불고기", "소불고기 한우불고기", ("소고기", "불고기")),
    "돼지불고기": FoodTag("menus", "돼지불고기 고추장불고기", "돼지불고기 고추장불고기 돈육불고기", ("돼지고기", "불고기")),
    "족발": FoodTag("menus", "족발", "족발", ("돼지고기",)),
    "보쌈": FoodTag("menus", "보쌈", "보쌈", ("돼지고기",)),
    "수육": FoodTag("menus", "수육", "수육", ("고기",)),
    "돈가스": FoodTag("menus", "돈가스 돈까스 돈카츠 돈까츠 돈커틀릿",
                    "돈까스 돈가스 돈카츠 돈까츠 포크커틀릿 등심까스 히레카츠 로스카츠", ("돼지고기", "튀김")),
    "치킨": FoodTag("menus", "치킨", "치킨 통닭 닭튀김 닭강정", ("닭고기",)),
    "후라이드 치킨": FoodTag("menus", "후라이드치킨 프라이드치킨 후라이드 프라이드",
                        "후라이드치킨 프라이드치킨 후라이드 프라이드", ("치킨", "튀김")),
    "닭발": FoodTag("menus", "닭발 불닭발", "닭발 불닭발", ("닭고기",)),
    "버거": FoodTag("menus", "햄버거 버거", "햄버거 버거"),
    "탕수육": FoodTag("menus", "탕수육", "탕수육", ("돼지고기", "튀김")),
    "짜장면": FoodTag("menus", "짜장면 자장면 짜장 자장", "짜장면 자장면", ("면",)),
    "간짜장": FoodTag("menus", "간짜장 간자장", "간짜장 간자장", ("짜장면",)),
    "쟁반짜장": FoodTag("menus", "쟁반짜장 쟁반자장", "쟁반짜장 쟁반자장", ("짜장면",)),
    "삼선짜장": FoodTag("menus", "삼선짜장 삼선자장", "삼선짜장 삼선자장", ("짜장면",)),
    "짜장밥": FoodTag("menus", "짜장밥 자장밥", "짜장밥 자장밥"),
    "피자": FoodTag("menus", "피자", "피자"),
    "라멘": FoodTag("menus", "라멘 라면일식", "라멘", ("면",)),
    "회": FoodTag("menus", "회 생선회 사시미 활어회", "생선회 횟감 사시미 모둠회 모듬회 숙성회 활어회 회덮밥 회무침 연어회 광어회 참치회",
                 ("생선",)),
    "육회": FoodTag("menus", "육회", "육회", ("소고기",)),
    "초밥": FoodTag("menus", "초밥 스시", "초밥 스시"),
    "떡볶이": FoodTag("menus", "떡볶이 떡복이", "떡볶이 떡복이", ("분식",)),
    "칼국수": FoodTag("menus", "칼국수 칼국슈", "칼국수 칼국슈", ("국물", "면")),
    "쌀국수": FoodTag("menus", "쌀국수", "쌀국수", ("국물", "면")),
    "국밥": FoodTag("menus", "국밥", "국밥", ("국물",)),
    "김밥": FoodTag("menus", "김밥 김빱", "김밥 김빱", ("간편식",)),
    "볶음밥": FoodTag("menus", "볶음밥 볶음밥류", "볶음밥", ("볶음", "든든한식사")),
    "냉면": FoodTag("menus", "냉면 물냉 비냉", "냉면 물냉 비냉", ("면", "시원한음식")),
    "해장국물": FoodTag("categories", "해장 숙취 술병 술병났음 술병났어 속풀리는 속풀만한",
                   "국밥 순대국 순댓국 곰탕 해장국 설렁탕 북엇국 황태국 콩나물국 갈비탕 어묵탕 육개장 짬뽕", ("국물",)),
    "순댓국": FoodTag("menus", "순댓국 순대국", "순댓국 순대국 순대국밥", ("국밥",)),
    "해장국": FoodTag("menus", "해장국 뼈해장국", "해장국 뼈해장국", ("국물",)),
    "육개장": FoodTag("menus", "육개장", "육개장", ("국물", "얼큰한맛")),
    "찌개": FoodTag("menus", "찌개", "찌개", ("국물",)),
    "마라탕": FoodTag("menus", "마라탕", "마라탕", ("국물", "매운맛")),
    "마라샹궈": FoodTag("menus", "마라샹궈 마라샹궈우", "마라샹궈", ("매운맛", "볶음")),
    "짬뽕": FoodTag("menus", "짬뽕", "짬뽕 백짬뽕 하얀짬뽕 굴짬뽕", ("매운맛", "국물", "면")),
}

FIELD_WEIGHTS = {"categories": 2, "ingredients": 3, "flavors": 2, "cooking_methods": 2, "menus": 4}
CATEGORY_TAGS = {
    name: tag for name, tag in (
        ("한식", "한식"), ("일식", "일식"), ("중식", "중식"), ("양식", "양식"),
        ("분식", "분식"), ("디저트/베이커리", "디저트"),
    )
}


def normalize(text):
    return "".join(unicodedata.normalize("NFKC", text).casefold().split())


def suggestion_pattern(name):
    term = normalize(name)
    # '김치전'이나 '파전'이 '김치전골'이나 '대파전골'과 일치하지 않게 한다.
    return re.compile(re.escape(term) + (r"(?!골)" if term.endswith("전") else ""))


def word_index(field):
    index = {}
    for name, tag in FOOD_TAGS.items():
        for word in getattr(tag, field).split():
            index.setdefault(word, []).append(name)
    return index


QUERY_TAGS = word_index("aliases")
MENU_TAGS = word_index("menu_words")


def longest_first(words):
    return sorted(words, key=lambda word: (-len(word), word))


def alias_pattern(word):
    if len(word) == 1:
        return rf"(?<![가-힣]){re.escape(word)}(?=(?:[을를이가은는])?(?![가-힣]))"
    return r"\s*".join(map(re.escape, word))


QUERY_PATTERN = re.compile("|".join(map(alias_pattern, longest_first(QUERY_TAGS))))
MENU_PATTERN = re.compile("|".join(map(re.escape, longest_first(MENU_TAGS))))
SECONDARY_TAGS = {
    tag: re.compile("|".join(FOOD_TAGS[tag].menu_words.split()))
    for tag in ("시원한음식", "가벼운식사", "단백질식사", "든든한식사", "바삭한음식", "간편식", "나눔메뉴", "부드러운음식", "해장국물")
}
SWEETS = re.compile(r"케이[크킥]|쿠키|초콜릿|초코칩|와플|크로플|휘낭시에|마카롱|티라미수|빙수|아이스크림|브라우니|타르트|푸딩|도넛|허니브레드")
MILD_WORDS = re.compile(r"순한맛|순한|안매운|맵지않은|매운맛없음|매운맛제외|안맵|맵기없음|백짬뽕|하얀짬뽕")
ADD_ON_WORDS = re.compile(
    r"^(?!.*\+).*(?:추가|토핑|소스|다대기)(?:\([^)]*\)|\[[^\]]*\])*$|"
    r"추가(?:토핑|소스|육수|사리)|추가(?:\d+(?:g|ml|개|인분))$|국밥다대기|(?:냉면|모밀|국밥)(?:육수|양념장|사리)(?:\([^)]*\)|\d*(?:ml|팩)?)$|^(?:맛있는|서비스)?(?:국물|육수)\d*(?:ml|l|팩|컵)?$"
)
NEGATED_MENU_WORDS = re.compile(r"(?<=[(\[/,])[가-힣]+(?:x|×|없음|미포함)(?=[)\]/,]|$)")
SIDE_WORDS = re.compile(
    r"^(?:\[[^\]]*\]|\([^)]*\)|\d+(?:\.\d+)?인분)*"
    r"(?:공깃밥|공기밥|대접밥|밥추가|햇반|(?:코카|펩시)?(?:제로)?콜라(?:제로)?|(?:칠성)?사이다(?:제로)?|"
    r"스프라이트(?:제로)?|오란씨|오란시|환타(?:파인|오렌지)?|아이스티|식혜|생수|음료|"
    r"[^+\[\]()]{0,24}(?:쥬스|주스|에이드|아메리카노|스무디)|"
    r"참이슬(?:후레쉬|오리지널)?|처음처럼|새로|시원(?=\d+ml)|카스|테라|소주|맥주)"
    r"(?:\W*(?:\d+(?:\.\d+)?)?(?:개|캔|ml|l)?\W*)$"
)

# '짬뽕'과 '짬뽕맛 만두'를 구별하도록 메뉴의 끝말과 분량 표기를 함께 본다.
MEAL_NAMES = {
    word for tag in FOOD_TAGS.values() if tag.field == "menus" for word in tag.menu_words.split()
} - {"치킨", "횟감"}
MEAL_NAMES.update("""
    덮밥 비빔밥 오므라이스 카레라이스 잡채밥 솥밥 쌈밥 컵밥 정식 백반 도시락 혼밥세트 한상
    국수 우동 짜장 자장 라면 소바 모밀 쫄면 파스타 스파게티 리조또 리조토 라자냐 뇨끼
    짜글이 곰탕 설렁탕 삼계탕 감자탕 추어탕 매운탕 떡국 만두국 만둣국 전골 샤브샤브
    김치찜 찜닭 닭갈비 닭도리탕 닭볶음탕 갈비찜 목살구이 스테이크 양념치킨 로스트치킨
    샌드위치 샐러드 포케 토스트 전복죽 야채죽 채소죽 소고기죽 호박죽 닭죽
""".split())
MEAL_DISH = re.compile(
    r"(?:" + "|".join(map(re.escape, longest_first(MEAL_NAMES))) + r")"
    r"(?:정식|도시락|세트|set|단품|보통|곱[배빼]기|한마리|반마리|[sml대중소]|[\d.~,/]+(?:인분?|인용|줄|판|장|kg|g))*$"
)
MEAL_SIDE = re.compile(
    r"맛보기|간식|피카[츄추]|용가리|비조리|컵라면|반찬(?:만|도시락|세트)|콘샐러드|떡산적스테이크|"
    r"(?:떡갈비(?:스테이크)?(?:\d+(?:장|개))?|(?:잼|버터|오레오|로투스|생크림)토스트)$|"
    r"(?:한입|미니|한쪽|꼬마|후식)(?:수제|냉)?(?:우동|모밀|냉면|돈[까가]스)|"
    r"\[(?:사이드|반찬|곁들임)\]|\((?:사이드|반찬|곁들임)\)"
)


@lru_cache(maxsize=24_000)
def meal_serving(label, category):
    # 장식용 머리말과 함께 오는 곁들임은 본메뉴 이름에서 분리한다.
    # '제육덮밥 + 반찬'은 식사지만 '[국밥집] 깍두기'는 반찬이다.
    label = re.sub(r"\[[^\]]*\]|\([^)]*\)", lambda m: "[사이드]" if MEAL_SIDE.search(m[0]) else "", label)
    for name in label.split("+"):
        if ADD_ON_WORDS.search(name) or MEAL_SIDE.search(name):
            continue
        if MEAL_DISH.search(name) or (category == "치킨" and name.endswith(("치킨", "한마리", "반마리"))):
            return True
    return False


NEGATIVE_FLAVORS = (
    ("매운맛", re.compile(r"맵찔이(?:라서|라|인데|예요|에요)?|안\s*매운(?:\s*맛)?|안\s*맵(?:게|고|지|다|습니다)|맵\s*지\s*않(?:은|게|는|고|아(?:요)?|다)|매운\s*맛\s*없는")),
    ("기름진맛", re.compile(r"(?:기름지|느끼하)\s*지\s*않(?:은|게|는|고|아(?:요)?|다)|안\s*느끼한")),
)
EXCLUSION_MARKER = re.compile(
    r"(?:둘\s*다\s*|전부\s*)?(?:빼\s*(?:고|줘(?:요)?|주(?:세요|시고|실래요))|제외(?:\s*(?:하고|해\s*줘|한|해서))?|말고|없이|없는)|"
    r"(?:(?:둘\s*다|전부|건|것은?|거는?|맛은?|음식은?)\s*)?(?:싫(?:어(?:요)?|고|은데|다|습니다)|(?:못|안)\s*먹(?:어(?:요)?|는데|는|고|거든(?:요)?|습니다)|피하고\s*싶(?:어|다|어요))"
)
EXCLUSION_WORD = re.compile(
    r"(?P<term>[\w]+)(?:\s+(?:들어\s*(?:간|있는)|포함된))?"
    r"(?:\s+(?:맛|요리|음식|메뉴|거|것|걸|건)[을를은는이가]?)?$"
)
EXCLUSION_JOIN = re.compile(r"(?:[,·/]|이랑|랑|하고|및|그리고|과|와)$")
AMOUNT_SMALL = r"(?:\d[\d,]*|(?:(?:[\d일이삼사오육칠팔구]?[천백십]\s*)+[일이삼사오육칠팔구]?|[일이삼사오육칠팔구]))"
AMOUNT = rf"(?:(?:\d[\d,]*(?:\.\d+)?|[일이삼사오육칠팔구십]+)?\s*만(?:\s*{AMOUNT_SMALL})?|{AMOUNT_SMALL})"
BUDGET = re.compile(
    rf"(?:(?:{AMOUNT})\s*(?:원\s*)?[~～–-]\s*)?(?P<amount>{AMOUNT})\s*원"
    r"(?:\s*(?P<rule>미만|이하|이내|내로|정도|까지|어치|안으로|넘지\s*않는|안\s*넘는|컷)(?:로)?)?(?:이야|이에요|입니다)?"
)
LABELED_BUDGET = re.compile(
    rf"(?<!\w)(?:예산[은는]?|최대)\s*(?P<amount>{AMOUNT})(?!\w)"
    r"(?:\s*(?P<rule>미만|이하|이내|내로|정도|까지)(?:로)?)?"
)
DINE_VERB = re.compile(r"먹고\s*싶|먹을\s*수\s*있는")
CRAVING = re.compile(r"[땡당](?:긴다|김|기네(?:요)?|겨(?:요)?|기는|기는데(?:요)?|긴데|길\s*때)|생각\s*나(?:는데|는|네|요|서)?")
REQUEST_WORDS = re.compile(
    r"(?<![가-힣])(?:하나도\s*)?(?:없(?:어(?:요)?|나|노)|있(?:어(?:요)?|나|니))(?=[\s?!.~]|$)|"
    r"(?:골라|추천해|찾아)\s*(?:주시겠어요|주실래요|주세요|줘요|줘)|"
    r"(?:추천\s*)?부탁(?:드립니(?:다|당)|드려요|할게(?:요)?|해요|해)|주세요|(?:있|없)(?:을까(?:요)?|나요|을런지)|"
    r"시켜\s*(?=먹)|먹을래(?:요)?|먹을게(?:요)?|"
    r"먹을\s*(?:건데|까\s*하는데|만한)|먹고픈데|시킬\s*건데|시키려(?:구|고)|"
    r"(?:한|두)\s*(?:그릇|줄|판)(?![가-힣])|하나만|뭐가\s*괜찮을까|때울래|갈래|가능[?？]|"
    r"먹고\s*싶(?:은데(?:요)?|어요|어|다|네|은)?|먹을\s*수\s*있는|"
    r"추천\s*(?:해\s*(?:줘요|줘|주세요|주실래요)?|좀|부탁(?:해요)?)?|"
    r"찾아\s*(?:주세요|줘)|위주로|(?<!\w)(?:예산[은는]?|최대|오늘[은도]?|그냥|가급적|제발|뭔가)(?!\w)"
)
FILLER_WORDS = {
    "총",
    "집", "가게", "가게가", "가게는", "파는", "곳", "식당",
    "거", "것", "거나", "거나요", "걸로", "그리고", "근데", "랑", "로", "요", "도", "를", "을", "조금", "좀", "추천", "만", "류",
    "요리", "요리가", "요리로", "음식", "음식이", "음식은", "음식을", "음식으로", "음식으로는", "메뉴", "메뉴가", "메뉴를", "메뉴로", "식사", "거로", "걸", "걸요", "인", "이", "가", "은", "는", "과", "와", "으로", "으로는", "점심은", "저녁은", "뭐", "하나", "할",
}
KOREAN_DIGITS = dict(zip("일이삼사오육칠팔구", range(1, 10)))
SMALL_UNITS = {"천": 1000, "백": 100, "십": 10}


@dataclass(frozen=True)
class Taste:
    preferred: tuple[str, ...]
    excluded: tuple[str, ...]
    literal: str
    excluded_literals: tuple[str, ...]
    budget: int | None
    direct_phrases: tuple[str, ...]

    def as_dict(self):
        analysis = {
            **{f"preferred_{field}": [] for field in FIELD_WEIGHTS},
            "excluded_ingredients": [], "excluded_flavors": [], "excluded_menus": [],
            "requirements": [], "budget": self.budget,
        }
        for tag in self.preferred:
            analysis[f"preferred_{FOOD_TAGS[tag].field}"].append(tag)
        if self.literal:
            analysis["preferred_menus"].append(self.literal)
        for tag in self.excluded:
            field = FOOD_TAGS[tag].field
            field = field if field in ("ingredients", "flavors") else "menus"
            analysis[f"excluded_{field}"].append(tag)
        analysis["excluded_menus"].extend(self.excluded_literals)
        return analysis


def money_amount(text):
    text = normalize(text).replace(",", "")
    if "만" in text:
        high, low = text.split("만", 1)
        return money_amount(high or "1") * 10_000 + money_amount(low)
    if not text:
        return 0
    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        return Decimal(text)
    result, digit = 0, None
    for part in re.findall(r"\d+|[일이삼사오육칠팔구천백십]", text):
        if part in SMALL_UNITS:
            result += (digit if digit is not None else 1) * SMALL_UNITS[part]
            digit = None
        else:
            digit = KOREAN_DIGITS[part] if part in KOREAN_DIGITS else int(part)
    return result + (digit or 0)


def clean_phrase(text):
    words = [word for word in re.findall(r"[\w]+", text) if word not in FILLER_WORDS]
    phrase = " ".join(words)
    return phrase[:-1] if len(phrase) > 1 and phrase.endswith(("을", "를")) else phrase


def read_terms(text):
    terms = []

    def take_tag(match):
        terms.extend(QUERY_TAGS[normalize(match[0])])
        return " "

    return terms, clean_phrase(QUERY_PATTERN.sub(take_tag, text))


def exclusion_words(prefix):
    """제외 표현 앞의 단어와 접속어를 뒤에서부터 읽는다."""
    words = []
    rest = prefix.rstrip()
    while match := EXCLUSION_WORD.search(rest):
        words.append(match["term"])
        start = match.start()
        before = rest[:start].rstrip()
        join = EXCLUSION_JOIN.search(before)
        if join is None:
            break
        rest = before[:join.start()].rstrip()
        if join[0] == ",":
            clause = re.split(r"[,.;!?|]", rest)[-1]
            terms, _ = read_terms(clause)
            if any(FOOD_TAGS[tag].field == "flavors" for tag in terms):
                break
    return (start, reversed(words)) if words else (len(prefix), ())


def analyze_taste(query):
    text = re.sub(r"ㄴㄴ", " 말고 ", query)
    text = re.sub(r"(?:점|저)메추|ㅊㅊ|ㄱㄱ|ㄱ[?？]|[ㅋㅎㅠㅜ]+", " ", text)
    text = unicodedata.normalize("NFKC", text).casefold()
    text = re.sub(r"부담\s*없이", "편안하게", text)
    text = re.sub(r"([가-힣]{2,}?)(?:이|가|을|를)\s+(?:듬뿍\s*)?(?:올라간|들어간|들어있는|올린)", r"\1 ", text)
    meal_sentence = DINE_VERB.search(text) or CRAVING.search(text)
    text = CRAVING.sub(" ", text)
    limits, excluded, excluded_literals = [], [], []

    def take_budget(match):
        amount = int(money_amount(match["amount"])) - (match["rule"] == "미만")
        limits.append(max(0, min(MAX_BUDGET, amount)))
        return " | "

    text = LABELED_BUDGET.sub(take_budget, BUDGET.sub(take_budget, text))
    text = REQUEST_WORDS.sub(" | ", text)
    for tag, pattern in NEGATIVE_FLAVORS:
        text, count = pattern.subn(" | ", text)
        if count:
            excluded.append(tag)

    spans, end = [], 0
    for match in EXCLUSION_MARKER.finditer(text):
        start, words = exclusion_words(text[end:match.start()])
        for item in words:
            tags, literal = read_terms(item)
            if tags and not literal:
                excluded.extend(tags)
            elif literal:
                excluded_literals.append(re.sub(r"[을를은는이가]$", "", item) if len(item) > 2 else item)
        spans.append((end + start, match.end()))
        end = match.end()
    for start, end in reversed(spans):
        text = text[:start] + " | " + text[end:]
    preferred, literal = read_terms(text)
    phrase = clean_phrase(text)
    direct_phrases = [phrase] if phrase else []
    if meal_sentence and len(phrase) > 2 and phrase.endswith(("이", "가", "은", "는")):
        direct_phrases.append(phrase[:-1])
    return Taste(
        tuple(dict.fromkeys(preferred)), tuple(dict.fromkeys(excluded)), literal,
        tuple(dict.fromkeys(excluded_literals)), min(limits, default=None), tuple(direct_phrases),
    )


@lru_cache(maxsize=24_000)
def menu_tags(label, category):
    """긴 표기를 우선한다. 예를 들어 우삼겹은 삼겹살 표기로 쪼개지지 않는다."""
    scan = NEGATED_MENU_WORDS.sub("", label)
    scan = re.sub(r"스프라이트|도시락김(?:구이)?|피자네소금빵|피자맛|치킨무(?!침)|짬뽕(?:맛|군)?만두|[짜자]장면맛(?=과자|스낵|칩)", "", scan)
    tags = {tag: 3 for match in MENU_PATTERN.finditer(scan) for tag in MENU_TAGS[match[0]]}
    # 한 표기에 여러 음식 특성이 겹칠 수 있다. 긴 메뉴명 매칭과 별도로 읽는다.
    for tag, pattern in SECONDARY_TAGS.items():
        if pattern.search(scan):
            tags.setdefault(tag, 2)
    if SWEETS.search(scan):
        tags.setdefault("디저트", 3)
        tags.setdefault("단맛", 2)
    if label == "회":
        tags["회"] = 3
    if re.search(r"(?:^|[+(/,])(?:옛날|손|유니)?[짜자]장(?=$|[+()/,]|곱[빼배]기|보통|[12]인분)", scan):
        tags["짜장면"] = 3
    pending = list(tags)
    while pending:
        for parent in FOOD_TAGS[pending.pop()].related:
            if parent not in tags:
                tags[parent] = 2
                pending.append(parent)
    if MILD_WORDS.search(label) or "순한맛" in tags:
        for flavor in ("매운맛", "얼큰한맛"):
            if tags.get(flavor, 0) < 3:
                tags.pop(flavor, None)
    plain_soup = re.search(r"국밥|순[대댓]국|곰탕|설렁탕|미역국|갈비탕|삼계탕|만[둣두]국|떡국|사골칼국수", scan)
    if plain_soup and "매운맛" not in tags and not re.search(r"얼큰|매콤|고추|김치|불맛|마라|크림|국밥보다|밀키트", scan):
        tags.setdefault("담백한맛", 2)
        tags.setdefault("국물", 2)
    if "구이" in tags and "생선" in tags and "매운맛" not in tags and not re.search(r"양념|고추|치즈|버터|마요", scan):
        tags.setdefault("담백한맛", 2)
    if category in CATEGORY_TAGS:
        tags.setdefault(CATEGORY_TAGS[category], 1)
    return tags


class MenuMatcher:
    def __init__(self, taste, broad, related_menus=None, *, suggested=()):
        self.taste = taste
        self.literal = normalize(taste.literal)
        self.exclusions = tuple(normalize(word) for word in taste.excluded_literals)
        self.direct = tuple((normalize(phrase), phrase) for phrase in taste.direct_phrases)
        self.broad = broad
        self.related_menus = related_menus or {}
        self.suggested = tuple((suggestion_pattern(name), name) for name in suggested)
        self.weights = {tag: FIELD_WEIGHTS[FOOD_TAGS[tag].field] for tag in taste.preferred}
        self.total_weight = sum(self.weights.values()) + (4 if self.literal else 0)

    def group_serving(self, name, category):
        label = normalize(name)
        if self.literal and self.literal in label:
            return True
        if "디저트" in self.weights and "디저트" in menu_tags(label, ""):
            return True
        return meal_serving(label, category)

    def rate(self, name, category):
        """None은 제외 메뉴. 핵심 메뉴가 되려면 요청한 긍정 조건을 모두 충족해야 한다."""
        label = normalize(name)
        tags = menu_tags(label, category) if self.total_weight or self.taste.excluded else {}
        if any(tag in tags for tag in self.taste.excluded) or any(term in label for term in self.exclusions):
            return None
        add_on = bool(ADD_ON_WORDS.search(label))
        if self.suggested:
            if not add_on and not SIDE_WORDS.search(label) and self.weights.keys() <= tags.keys():
                for index, (pattern, suggestion) in enumerate(self.suggested):
                    if pattern.search(label):
                        return 100 - 12 * index, (*self.weights, suggestion), True
            return 0, (), False
        if not self.total_weight:
            return 0, (), self.broad and not add_on and not SIDE_WORDS.search(label)

        matched = tuple(tag for tag in self.weights if tag in tags)
        earned = sum(self.weights[tag] * tags[tag] for tag in matched)
        matched_weight = sum(self.weights[tag] for tag in matched)
        literal_match = self.literal and self.literal in label
        semantic_score = self.related_menus.get(name, 0)
        if literal_match:
            matched += (self.taste.literal,)
            earned += 12
            matched_weight += 4
        elif semantic_score and not add_on and not SIDE_WORDS.search(label):
            matched += (self.taste.literal,)
            earned += round(12 * semantic_score)
            matched_weight += 4
        denominator = 3 * self.total_weight
        core = matched_weight == self.total_weight
        direct_match = next((phrase for term, phrase in self.direct if term in label), "")
        if direct_match and not add_on and (core or normalize(direct_match) not in QUERY_TAGS):
            return 100, matched if core else (direct_match,), True
        if add_on and not literal_match:
            return 0, matched, False
        # 같은 조건을 충족해도 메뉴명에 직접 적힌 단서에 더 높은 점수를 준다.
        score = (60 + 40 * earned // denominator) if core else (59 * earned // denominator)
        return score, matched, core
