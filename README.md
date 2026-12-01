# 한입픽

[한입픽 열기](https://hanip-pick.vercel.app/) · [GitHub Pages 주소](https://aviniy.github.io/hanip-pick/)

먹고 싶은 음식을 한국어 문장으로 입력하면 취향과 예산에 맞는 메뉴를 찾아, 음식점마다 배달 최소 주문금액을 충족하는 가장 저렴한 조합을 계산합니다. 검색 분석과 추천은 Flask 서버에서 실행되며 API 키는 필요하지 않습니다. 음식점과 메뉴는 수집된 SQLite 데이터에서 읽습니다. 가격과 최소 주문금액은 수집 시점 기준이며 배달비, 할인, 필수 여부가 확인되지 않은 유료 옵션은 합계에서 제외합니다.

## 로컬에서 실행

Python 3.10 이상이 필요합니다. PowerShell에서 프로젝트 폴더를 열고 실행합니다.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m flask --app app run --host 127.0.0.1 --port 5080
```

[한입픽 열기](http://127.0.0.1:5080/) · [서버와 DB 상태](http://127.0.0.1:5080/api/health)

기존 정적 화면은 `dist/index.html`을 직접 열어 사용할 수 있습니다. 정적 화면의 문자열 검색과 가격 조합은 `dist/catalog.js`에 저장된 수집 시점의 사전 계산 결과를 사용합니다. 서버의 자연어 분석, 예산 검사, 실시간 조합 계산을 사용하려면 Flask를 실행합니다.

### 회원가입과 로그인

**회원가입**에서 기본 지역과 좋아하는 **음식 종류·맛·향**을 여러 개 선택하거나 건너뛸 수 있습니다. 취향을 저장하면 첫 화면의 **내 취향 추천**에서 일치하는 메뉴가 먼저 뜹니다. **취향 설정**에서 선택을 바꾸거나 좋아하는 메뉴를 적을 수 있습니다. 직접 검색하면 입력한 문장과 현재 지역·음식 종류로 결과를 계산합니다. 검색창을 비우면 다시 첫 화면의 추천을 보여 줍니다.

공개 서비스는 계정과 취향을 전용 PostgreSQL에 저장합니다. 로컬 실행에서는 Flask의 `instance/accounts.sqlite3`를 사용합니다. 비밀번호는 해시로 저장하며 로그인 상태는 브라우저 세션 쿠키로 유지합니다.

### 검색 예시

- `고기 먹고 싶어`
- `매운 고기 먹고 싶어. 해산물 빼고 1만 5천 원 이내`
- `제육볶음`
- `날이 추워서 몸 좀 녹이고 싶다`
- `부산에서 가성비 좋은 담백한 한식이 땡긴다. 1만 5천 원 이하`

문장에 지역을 쓰면 해당 시·도에서 찾습니다. 그 밖에는 화면에서 선택한 기본 지역을 사용하며 로그인하면 저장한 지역이 적용됩니다. 검색 결과의 음식 종류를 누르면 해당 종류만 모아 볼 수 있습니다. 가성비나 배달 최저가를 요청하면 최소 주문금액을 충족하는 메뉴 합계가 낮은 가게부터 표시합니다. 배달비와 할인은 합계에서 제외됩니다.

## 프로그램 구조

| 파일 | 역할 |
| --- | --- |
| `app.py` | Flask 페이지와 JSON API, 요청 검증과 오류 응답 |
| `dist/` | 기존 HTML, CSS, Vanilla JavaScript 화면과 정적 데이터 |
| `services/account_service.py` | 회원가입, 비밀번호 검증, 계정별 검색 설정 저장 |
| `services/database_service.py` | SQLite 읽기 전용 연결, 지역·카테고리 조회, 가게와 메뉴 조회 |
| `services/taste_analysis.py` | 음식 분류 사전, 한국어 검색 조건 추출, 메뉴 태그와 적합도 계산 |
| `services/semantic_search.py` | 한국어 문장 임베딩, 식사 상황 분류와 메뉴 유사도 검색 |
| `services/recommendation_service.py` | 메뉴 평가 결과, 제외 조건과 예산을 반영해 가게별 추천 결과 조립 |
| `recommend_combinations.py` | 서버의 동적 계획법과 정적 카탈로그 생성용 기존 함수 |
| `tests/` | pytest API 테스트, 자연어 검색 검증, 완전탐색 대조 |

### 자연어에서 메뉴 후보까지

1. Flask가 검색문, 지역, 카테고리, 예산을 검증하고 SQLite에서 필터에 맞는 가게와 메뉴를 읽습니다.
2. Python이 음식 특성과 제외 조건, 한글 금액을 읽습니다. 한국어 문장 임베딩으로 일상 표현과 식사 상황의 유사도를 비교하고, 직접 일치하는 메뉴가 없는 경우 실제 메뉴 이름과의 유사도도 활용합니다. 유사도가 낮으면 빈 결과를 반환할 수 있습니다. 모델은 앱에 포함되어 검색 시 외부 API를 호출하지 않습니다. [모델 출처와 라이선스](models/ko-food/NOTICE.md)
3. 메뉴 이름과 음식 카테고리를 기준으로 분류 태그를 계산합니다. 예를 들어 삼겹살은 고기 검색에, 제육볶음은 매운맛과 고기 조건을 찾는 검색에 활용할 수 있습니다. 메뉴명과 가게명을 직접 입력해도 검색할 수 있습니다.
4. 제외어 또는 제외 태그와 일치하는 메뉴를 주문 후보에서 빼고, 남은 메뉴는 일치한 선호 조건에 따라 점수를 받습니다. 추천 이유에는 점수 계산에 사용한 일치 조건이 표시됩니다.

SQLite의 메뉴 기본 키는 `(store_id, position)`입니다. API는 이를 `가게ID:메뉴순번` 문자열로 전달합니다. 서버는 SQLite에 저장된 메뉴 단가와 최소 주문금액으로 수량별 소계와 조합 총액을 계산합니다.

### 최소 주문금액 최적화

서버는 가게마다 양수 단일 가격이 표시된 메뉴를 사용합니다. 가격 범위, 품절 또는 판매 중단 표기, 리뷰 이벤트나 조건부 주문 표기, 단독 주문 가격으로 확인하기 어려운 1~100원 항목은 조합 후보에서 제외합니다. 수집 데이터에서 같은 메뉴를 여러 번 선택할 수 있다고 가정하고, 메뉴 ID 하나당 **최대 3개**를 허용합니다.

동적 계획법은 합계와 핵심 메뉴 포함 여부에 따라 현재까지 가장 좋은 조합을 저장합니다. 핵심 메뉴는 입력한 음식 선호에 해당하는 메뉴입니다. 예산이나 제외 조건만 입력한 경우 해당 조건을 통과한 메뉴로 검색합니다. 가격이 확인되는 같은 가게의 메뉴만 조합하고, 최소금액 미확인 가게는 별도로 표시합니다.

최소 주문금액을 충족하는 조합 가운데 **초과금액이 적은 순 → 선택한 서로 다른 메뉴의 적합도 점수 합이 높은 순 → 총수량이 적은 순 → 반복 수량이 적은 순**으로 선택합니다. 주문 전체의 적합도는 메뉴 점수의 합으로 100을 넘을 수 있습니다. 수량을 추가해도 같은 메뉴의 점수는 한 번만 더합니다.

## API

| 메서드와 경로 | 입력과 응답 |
| --- | --- |
| `GET /api/health` | SQLite 조회 결과와 추천 방식 `recommendation: local` |
| `GET /api/categories` | `categories`에 음식 카테고리 목록 |
| `GET /api/regions` | `regions`에 수집된 지역 목록 |
| `GET /api/restaurants` | 선택적 `region`, `category` 쿼리로 `restaurants` 목록 조회 |
| `GET /api/restaurants/<restaurant_id>` | `restaurant`에 가게 정보와 전체 메뉴 |
| `GET /api/feed` | 저장한 취향으로 정렬한 기본 추천. 선택적 `region`, `category`로 지역과 음식 종류를 지정 |
| `POST /api/recommend` | JSON 요청을 받아 분석과 가게별 주문 조합을 반환 |

```json
{
  "query": "매운 고기 먹고 싶어. 해산물 빼고 1만 5천 원 이내",
  "region": "부산",
  "category": null,
  "budget": 15000,
  "sort": "total_price"
}
```

- `query`는 최대 100자입니다. `category`를 생략하거나 `null`로 보내면 전체 음식 종류를 사용합니다. `budget`은 1~1,000,000원 사이의 선택적 정수 상한입니다.
- `sort`를 생략하면 문장의 가격 요청에 맞춰 정렬하고, 가격 요청이 없으면 핵심 메뉴의 취향 적합도 순으로 정렬합니다. 명시할 수 있는 값은 `recommended`, `excess_price`, `total_price`, `minimum_order`, `relevance`입니다. 응답의 `sort`와 `region`에 적용된 기준을 반환합니다. API에서 `region`을 생략하면 로그인한 계정의 지역을, `null`이면 전체 지역을 사용합니다. 문장에 명시한 지역이 우선합니다.
- `mode`는 `local`입니다. `analysis`는 분석된 취향과 조건을, 최상위 `budget`은 실제 적용한 예산을 담습니다.
- `results`에는 음식점 ID, 최소 주문금액, 총액, 초과금액, 주문 적합도, 추천 이유, 메뉴별 ID·단가·수량·소계·적합도가 포함됩니다. `unavailable`은 가게 이름이나 메뉴가 검색에 해당하지만 조합을 계산할 수 없는 가게와 사유를 담습니다.
- 검색 결과가 없으면 빈 배열을 반환합니다. 잘못된 입력은 400, 없는 가게는 404, 본문 초과는 413, JSON 형식이 아닌 요청은 415, DB 장애는 503을 반환합니다.

## 테스트

```powershell
python -m pytest -q
node --check dist/app.js
```

테스트는 자연어 검색과 메뉴 평가, 제외 조건과 예산, API 입력 검증을 확인합니다. 소규모 주문 문제 200개는 가능한 수량 조합을 모두 계산한 결과와 비교합니다. 실제 DB를 읽는 테스트도 포함되어 있습니다.

## 배포

공개 서비스는 Vercel에서 Flask 화면과 API를 같은 주소로 제공합니다. GitHub Pages의 루트와 기존 `dist/` 링크도 이 서비스로 이동합니다. 음식점 SQLite는 배포본에 포함되며 회원 정보는 Neon PostgreSQL에 보관됩니다.

새 환경에서는 PostgreSQL에 `services/accounts.sql`을 먼저 적용합니다. 앱 전용 DB 역할에 `accounts` 테이블 조회·추가·갱신과 ID 시퀀스 사용 권한을 부여합니다. Vercel 프로젝트의 프로덕션 비밀 환경 변수에 TLS를 사용하는 연결 문자열 `HANIP_DATABASE_URL`과 무작위 세션 서명 키 `HANIP_SESSION_KEY`를 설정합니다. 서명 키는 재배포할 때도 같은 값을 사용합니다. 배포 명령은 `vercel deploy --prod`입니다.

서버에 `app.py`, `services/`, `models/ko-food/`, `recommend_combinations.py`, `import_catalog.py`, `dist/`, `data/restaurants.sqlite3`와 의존성을 준비합니다. 운영용 WSGI 서버에서 `app:app`을 실행하고 브라우저 화면과 API를 같은 호스트에서 제공합니다. Windows에서 Waitress를 쓰는 예시는 다음과 같습니다. [Flask의 Waitress 배포 문서](https://flask.palletsprojects.com/en/stable/deploying/waitress/)

```powershell
python -m pip install -r requirements.txt waitress
waitress-serve --host 127.0.0.1 --port 8080 app:app
```

외부 공개 시 앞단에서 HTTPS와 `POST /api/recommend` 호출량 제한을 설정합니다. 서버는 SQLite를 읽기 전용으로 엽니다. 정적 호스팅에서 `dist/`만 배포하면 저장된 카탈로그 조회와 문자열 검색을 사용할 수 있습니다.

## 데이터 출처와 한계

- 충북 중식당 25곳의 주소와 짜장 메뉴 가격은 충청북도 착한가격업소 2026년 9월 23일 자료의 대표품목과 가격입니다. 원본의 표기를 보존하며 배달 가격과 최소 주문금액은 미확인으로 표시합니다. [충청북도 착한가격업소](https://www.data.go.kr/data/15083301/fileData.do)
- 대구 데이터는 대구푸드 API의 대구 중구 메뉴와 가게 정보를 사용합니다. 해당 출처의 배달 최소 주문금액은 SQLite에서 `NULL`로 관리합니다. [공공데이터포털 대구광역시 맛집 API](https://www.data.go.kr/data/15057236/openapi.do)
- `collect_delivery.py`는 롯데잇츠 서울 상계점과 부산 문현점 데이터를 저장합니다. `python import_coupangeats.py <결과.json>`은 Apify 결과를 매장 ID 기준으로 합칩니다. `python import_catalog.py`로 SQLite와 정적 카탈로그를 재생성할 수 있습니다. 두 작업은 스냅샷을 갱신하므로 갱신 의도가 있을 때 실행합니다.
- 대구 동성로 든해는 대구푸드와 쿠팡이츠 데이터를 같은 가게로 연결해 쿠팡이츠 배달 메뉴와 주문금액을 표시합니다. 지역은 매장 주소 시·도를 우선하고 불명확하면 조회 지점을 사용합니다.
- 지역은 가게 위치 필터입니다. 실제 배송 가능 여부, 실시간 가격, 재고, 알레르기 안전성은 가게에서 확인해야 합니다.
- 문장 유사도와 메뉴 표기로 추정한 맛이나 식감은 실제 조리법과 다를 수 있습니다. 메뉴명에 나타나지 않는 재료는 가게에 확인해야 합니다.

[구현 설명과 발표·시연 가이드](docs/implementation.md)
