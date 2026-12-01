"""한국어 문장과 음식 설명을 같은 공간에 임베딩해 코사인 유사도를 구한다."""
from functools import lru_cache
import json
from pathlib import Path
import re
import unicodedata

import numpy as np


MODEL = Path(__file__).resolve().parents[1] / "models" / "ko-food"
# 각 설명은 메뉴에 직접 적히지 않는 식사 상황과 음식 특성을 연결한다.
INTENTS = {
    "담백한맛": ("자극 없이 깔끔하고 부담 없는 맛", "속이 편안한 음식", "속 편하게 먹기 좋은 것", "간이 세지 않고 슴슴한 한 끼", "아이와 먹을 순하고 부드러운 음식"),
    "매운맛": ("입안이 얼얼하고 화끈한 맛", "스트레스를 날릴 화끈한 한 끼", "땀날 만큼 불맛 나고 자극적인 음식", "입에서 불이 날 만큼 스트레스를 풀고 싶다", "입에 불나는 맛"),
    "국물": ("추운 날 몸을 녹이는 따뜻한 한 그릇", "비 오는 날 뜨끈하게 한 숟갈", "술 마신 다음 날 해장하고 싶다", "따뜻한 국물이 생각나는 날"),
    "시원한음식": ("더운 날 시원하게 먹을 음식", "더위를 식힐 차가운 한 그릇", "입맛 없는 여름에 먹고 싶은 시원한 메뉴"),
    "가벼운식사": ("채소 위주로 가볍게 한 끼", "다이어트 중이라 가볍게 먹고 싶어", "신선한 야채가 풍성한 식사", "운동하고 부담 없이 먹을 가벼운 식사", "칼로리가 낮은 산뜻한 메뉴", "운동 마치고 가볍게"),
    "단백질식사": ("단백질 위주의 식사를 원해", "운동 후 단백질 보충할 메뉴", "고단백 한 끼 근육 운동 식단"),
    "든든한식사": ("배가 많이 고파서 든든하게 먹고 싶어", "끼니를 걸러서 배를 꽉 채우고 싶다", "푸짐하고 포만감 있는 한 끼"),
    "단맛": ("기분 전환할 달콤한 간식", "당 충전이 필요해", "밥 먹고 입가심할 달달한 것"),
    "바삭한음식": ("겉이 바삭하고 씹는 재미가 있는 음식", "바삭바삭한 걸 한입 베어 물고 싶어", "겉바속촉한 메뉴"),
    "면": ("면발을 후루룩 먹을 수 있는 요리", "후루룩 한 그릇 비우고 싶다"),
    "고기": ("육즙 가득한 식사", "고깃집에서 씹는 맛을 즐기고 싶어"),
    "간편식": ("혼자 간단하게 해결할 한 끼", "잠깐 짬 내서 먹을 간편한 점심", "시간이 없어서 한 손에 들고 먹고 싶어"),
    "나눔메뉴": ("친구들이랑 여럿이 나눠 먹을 메뉴", "가족 모임에 함께 시켜 먹을 음식", "둘이서 나눠 먹고 싶어"),
    "부드러운음식": ("씹기 편하고 부드러운 음식", "입맛이 없어서 술술 넘어가는 한 끼", "아플 때 먹기 편한 식사"),
}


@lru_cache(maxsize=1)
def model():
    words = json.loads((MODEL / "vocab.json").read_text(encoding="utf-8"))
    return {word: i for i, word in enumerate(words)}, np.load(MODEL / "vectors.npy", mmap_mode="r", allow_pickle=False)


@lru_cache(maxsize=16000)
def embedding(text):
    vocab, vectors = model()
    ids = []
    for word in re.findall(r"[^\W_]+|[^\w\s]|_", unicodedata.normalize("NFKC", text)):
        pos, pieces = 0, []
        while pos < len(word):
            for end in range(len(word), pos, -1):
                token = word[pos:end] if pos == 0 else "##" + word[pos:end]
                if token in vocab:
                    pieces.append(vocab[token])
                    pos = end
                    break
            else:
                pieces = []
                break
        ids.extend(pieces)
    if not ids:
        return np.zeros(vectors.shape[1], dtype=np.float32)
    vector = vectors[ids].sum(axis=0, dtype=np.float32)
    return vector / max(float(np.linalg.norm(vector)), 1e-9)


@lru_cache(maxsize=1)
def intent_examples():
    return [(tag, np.stack([embedding(example) for example in examples])) for tag, examples in INTENTS.items()]


def closest_intent(text):
    words = text.split()
    parts = [embedding(text)]
    if len(words) >= 4:
        parts.extend(embedding(" ".join(words[i:i + 3])) for i in range(len(words) - 2))
    vectors = np.stack(parts).T
    scores = []
    for tag, examples in intent_examples():
        matches = examples @ vectors
        matches[:, 1:] -= 0.1
        scores.append((float(matches.max()), tag))
    ranked = sorted(scores, reverse=True)
    score, tag = ranked[0]
    return tag if score >= 0.48 and score - ranked[1][0] >= 0.07 else None


def similar_menus(text, names):
    vector = embedding(text)
    scores = {name: float(embedding(name) @ vector) for name in set(names)}
    cutoff = max(0.59, max(scores.values(), default=0) - 0.07)
    return {name: score for name, score in scores.items() if score >= cutoff}
