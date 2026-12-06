from pathlib import Path
import json
import os
import re
import secrets
import sqlite3

from flask import Blueprint, Flask, jsonify, request, send_from_directory, session
from werkzeug.exceptions import BadRequest, RequestEntityTooLarge, UnsupportedMediaType

from services.account_service import Accounts
from services.food_preferences import CHOICE_OPTIONS
from services.database_service import Catalog, restaurant_summary
from services.demo import demo_routes, repeat_state, today_passes
from services.recommendation_service import SORT_KEYS, menu_is_orderable, recommend
from services.taste_analysis import FOOD_TAGS, MAX_BUDGET


ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"
DATABASE = ROOT / "data" / "restaurants.sqlite3"
USERNAME = re.compile(r"[A-Za-z0-9_]{3,24}")
INGREDIENT_FILTERS = {name for name, tag in FOOD_TAGS.items() if tag.field == "ingredients"}


class InvalidInput(Exception):
    pass


def optional_text(value, field, limit=80):
    if value is None:
        return None
    if isinstance(value, str):
        value = value.strip()
        if not value or (len(value) <= limit and value.isprintable()):
            return value or None
    raise InvalidInput(f"{field}은(는) {limit}자 이내의 문자열이어야 합니다.")


def verified_filter():
    value = request.args.get("verified", "0")
    if value not in ("0", "1"):
        raise InvalidInput("최소 주문금액 확인 여부는 0 또는 1로 입력해 주세요.")
    return value == "1"


def json_object():
    payload = request.get_json()
    if not isinstance(payload, dict):
        raise InvalidInput("JSON 객체를 보내 주세요.")
    return payload


def account_credentials(payload, minimum_length):
    username = payload.get("username")
    if not isinstance(username, str) or not USERNAME.fullmatch(username.strip()):
        raise InvalidInput("아이디는 영문자, 숫자, 밑줄을 사용해 3~24자로 입력해 주세요.")
    password = payload.get("password")
    if not isinstance(password, str) or not minimum_length <= len(password) <= 128:
        raise InvalidInput(f"비밀번호는 {minimum_length}~128자로 입력해 주세요.")
    try:
        password.encode("utf-8")
    except UnicodeEncodeError:
        raise InvalidInput("비밀번호의 형식을 확인해 주세요.") from None
    return username.strip().lower(), password


def create_app(database=None, accounts_database=None, *, suggest_menus=None, session_cookie_name="hanip_pick_session"):
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = 8192
    app.json.ensure_ascii = False
    catalog_path = Path(DATABASE if database is None else database)
    catalog = Catalog(catalog_path)
    hosted = accounts_database is None and (bool(os.getenv("HANIP_DATABASE_URL")) or os.getenv("VERCEL") == "1")
    if hosted:
        from psycopg import Error as PostgresError
        from services.postgres_accounts import PostgresAccounts

        accounts = PostgresAccounts(os.environ["HANIP_DATABASE_URL"].strip())
        signing_key = os.environ["HANIP_SESSION_KEY"].strip()
        if len(signing_key) < 32:
            raise ValueError("세션 서명 키는 32자 이상이어야 합니다.")
    else:
        accounts_path = Path(app.instance_path) / "accounts.sqlite3" if accounts_database is None else Path(accounts_database)
        if catalog_path.resolve() == accounts_path.resolve():
            raise ValueError("음식점 데이터베이스와 계정 데이터베이스는 별도 파일이어야 합니다.")
        accounts = Accounts(accounts_path)
        signing_key = accounts.signing_key
    app.config.update(
        SECRET_KEY=signing_key,
        SESSION_COOKIE_SECURE=hosted,
        SESSION_COOKIE_NAME=session_cookie_name,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
    )

    def error_response(message, status):
        return jsonify(success=False, error=message), status

    @app.errorhandler(InvalidInput)
    def invalid_input(error):
        return error_response(str(error), 400)

    @app.errorhandler(BadRequest)
    def invalid_json(error):
        return error_response("JSON 요청 형식을 확인해 주세요.", 400)

    @app.errorhandler(UnsupportedMediaType)
    def unsupported_media(error):
        return error_response("Content-Type을 application/json으로 설정해 주세요.", 415)

    @app.errorhandler(RequestEntityTooLarge)
    def request_too_large(error):
        return error_response("요청이 너무 큽니다.", 413)

    @app.errorhandler(sqlite3.Error)
    def database_error(error):
        if request.blueprint == "account":
            # 연결 문자열이나 쿼리 인자 없이 운영 로그에 원인 유형만 남긴다.
            detail = str(error).lower()
            kind = next((text for text in (
                "password authentication failed", "certificate verify failed", "root certificate",
                "permission denied", "could not translate host name", "timeout expired",
                "channel binding", "connection refused", "does not exist", "ssl error",
            ) if text in detail), type(error).__name__)
            app.logger.error("Account database failure: %s (%s)", kind, getattr(error, "sqlstate", None))
        message = "데이터베이스에 연결할 수 없습니다." if request.blueprint == "account" else "음식점 데이터베이스에 연결할 수 없습니다."
        return error_response(message, 503)

    if hosted:
        app.register_error_handler(PostgresError, database_error)

    @app.get("/")
    def index():
        return send_from_directory(DIST, "index.html")

    @app.get(
        "/<any(style.css,app.js,catalog.js,grill.webp,dinner.webp,bibimbap.webp,"
        "'ai-search.webp','hanip-icon.webp','hanip-mark.webp',PretendardVariable.woff2,account.js,delivery.js,discovery.js):filename>"
    )
    def asset(filename):
        return send_from_directory(DIST, filename)

    @app.get("/assets/<path:filename>")
    def frontend_asset(filename):
        return send_from_directory(DIST / "assets", filename)

    @app.get("/api/health")
    def health():
        catalog.health()
        return jsonify(success=True, database="ok", recommendation="local")

    @app.get("/api/categories")
    def categories():
        return jsonify(success=True, categories=catalog.categories())

    @app.get("/api/regions")
    def regions():
        return jsonify(success=True, regions=catalog.regions())

    @app.get("/api/districts")
    def district_options():
        region = optional_text(request.args.get("region"), "지역")
        return jsonify(success=True, districts=catalog.districts(region) if region else [])

    def district_filter(region, value):
        district = optional_text(value, "시·군·구", 40)
        if district and (not region or district not in catalog.districts(region)):
            raise InvalidInput("선택한 지역에서 시·군·구를 다시 선택해 주세요.")
        return district

    @app.get("/api/restaurants")
    def restaurants():
        region = optional_text(request.args.get("region"), "region")
        category = optional_text(request.args.get("category"), "category")
        sort = request.args.get("sort", "default")
        if sort not in ("default", "name", "price", "minimum"):
            raise InvalidInput("지원하지 않는 가게 목록 정렬 방식입니다.")
        verified = verified_filter()
        store_ids = request.args.getlist("id")
        if len(store_ids) > 100 or any(not optional_text(key, "id", 160) for key in store_ids):
            raise InvalidInput("가게 ID는 한 번에 100개까지 지정할 수 있습니다.")
        try:
            page = int(request.args.get("page", 1))
            limit = int(request.args.get("limit", 100))
        except ValueError:
            raise InvalidInput("페이지와 페이지 크기는 정수로 입력해 주세요.") from None
        if page < 1 or not 1 <= limit <= 100:
            raise InvalidInput("페이지는 1 이상, 페이지 크기는 1~100으로 입력해 주세요.")
        district = district_filter(region, request.args.get("district"))
        listing = catalog.restaurant_page(region, category, store_ids or None, verified, sort, page, limit, district=district)
        return jsonify(success=True, **listing)

    @app.get("/api/restaurants/<restaurant_id>")
    def restaurant(restaurant_id):
        stores = catalog.restaurants(restaurant_id=optional_text(restaurant_id, "restaurant_id", 160))
        if not stores:
            return error_response("해당 음식점을 찾지 못했습니다.", 404)
        store = stores[0]
        return jsonify(success=True, restaurant={**restaurant_summary(store), "menus": [
            {**m, "orderable": menu_is_orderable(m)} for m in store["menus"]
        ]})

    @app.post("/api/recommend")
    def recommendations():
        payload = json_object()
        query = optional_text(payload.get("query"), "query", 100)
        if query is None:
            raise InvalidInput("검색어를 입력해 주세요.")
        region = optional_text(payload.get("region"), "region")
        if "region" not in payload and (account := current_account()):
            region = account["region"] or None
        category = optional_text(payload.get("category"), "category")
        budget = payload.get("budget")
        if budget is not None and (type(budget) is not int or not 1 <= budget <= MAX_BUDGET):
            raise InvalidInput(f"budget은 1~{MAX_BUDGET:,} 사이의 정수여야 합니다.")
        party_size = payload.get("party_size")
        if party_size is not None and (type(party_size) is not int or not 1 <= party_size <= 6):
            raise InvalidInput("함께 먹을 인원은 1~6명으로 선택해 주세요.")
        per_person_budget = payload.get("per_person_budget")
        if per_person_budget is not None and (type(per_person_budget) is not int or not 1 <= per_person_budget <= MAX_BUDGET):
            raise InvalidInput(f"1인 예산은 1~{MAX_BUDGET:,}원으로 입력해 주세요.")
        excluded = payload.get("excluded_ingredients", [])
        if (not isinstance(excluded, list) or len(excluded) > len(INGREDIENT_FILTERS)
                or any(not isinstance(name, str) or name not in INGREDIENT_FILTERS for name in excluded)):
            raise InvalidInput("목록에 있는 제외 재료를 선택해 주세요.")
        district = district_filter(region, payload.get("district"))
        sort = payload.get("sort")
        if "sort" in payload and (not isinstance(sort, str) or sort not in SORT_KEYS):
            raise InvalidInput("지원하지 않는 정렬 방식입니다.")
        verified = payload.get("verified", False)
        if type(verified) is not bool:
            raise InvalidInput("최소 주문금액 확인 여부를 선택해 주세요.")
        try:
            data = recommend(catalog, query, region, category, budget, sort, verified_only=verified,
                             suggest_menus=suggest_menus if not hosted else None, district=district,
                             party_size=party_size, per_person_budget=per_person_budget, excluded_ingredients=excluded)
        except ValueError as error:
            raise InvalidInput(str(error)) from error
        response = jsonify(data)
        response.cache_control.no_store = True
        return response

    @app.get("/api/feed")
    def preference_feed():
        account = current_account()
        region = optional_text(request.args.get("region", account["region"] if account else None), "region")
        category = optional_text(request.args.get("category"), "category")
        district = district_filter(region, request.args.get("district"))
        passes = set()
        ordered = []
        if account:
            with accounts.statements() as execute:
                passes.update(today_passes(execute, account["id"]))
                repeat = repeat_state(execute, account["id"])
                if repeat["enabled"]:
                    ordered = repeat["dishes"]
        response = jsonify(recommend(
            catalog, None, region, category,
            choices=json.loads(account["taste_choices"]) if account else {},
            preference=account["preference"] if account else "",
            passes=passes, repeat_dishes=ordered, verified_only=verified_filter(), district=district,
        ))
        response.cache_control.no_store = True
        response.vary.add("Cookie")
        return response

    account_api = Blueprint("account", __name__, url_prefix="/api/account")

    def current_account():
        account_id = session.get("account_id")
        return accounts.get(account_id) if type(account_id) is int else None

    def account_state(account, status=200):
        token = session.get("csrf_token")
        if not isinstance(token, str) or not token or not token.isascii():
            token = session["csrf_token"] = secrets.token_urlsafe(32)
        public = None if account is None else {key: account[key] for key in ("username", "preference", "region")}
        if public is not None and (choices := json.loads(account["taste_choices"])):
            public["choices"] = choices
        return jsonify(success=True, account=public, choice_options=CHOICE_OPTIONS, csrf_token=token), status

    def switch_account(account, status=200):
        session.clear()
        if account is not None:
            session["account_id"] = account["id"]
        return account_state(account, status)

    def account_preferences(payload):
        preference = payload.get("preference")
        if isinstance(preference, str):
            preference = " ".join(preference.split())
        preference = optional_text(preference, "취향", 100) or ""
        region = optional_text(payload.get("region"), "지역") or ""
        if region and region not in catalog.regions():
            raise InvalidInput("목록에서 지역을 선택해 주세요.")
        choices = None
        if "choices" in payload:
            supplied = payload["choices"]
            if not isinstance(supplied, dict) or supplied.keys() - CHOICE_OPTIONS.keys():
                raise InvalidInput("취향 항목을 확인해 주세요.")
            selected = {}
            for group, options in CHOICE_OPTIONS.items():
                values = supplied.get(group, [])
                if not isinstance(values, list) or any(value not in options for value in values):
                    raise InvalidInput("목록에서 취향을 선택해 주세요.")
                if values:
                    selected[group] = [value for value in options if value in values]
            choices = json.dumps(selected, ensure_ascii=False)
        return preference, region, choices

    @account_api.before_request
    def check_csrf():
        if request.method not in ("POST", "PUT"):
            return None
        token = session.get("csrf_token")
        provided = request.headers.get("X-CSRF-Token", "")
        if (not isinstance(token, str) or not token or not token.isascii() or not provided.isascii()
                or not secrets.compare_digest(token, provided)):
            return error_response("페이지를 새로고침하고 다시 시도해 주세요.", 403)
        return None

    @account_api.after_request
    def prevent_account_caching(response):
        response.cache_control.no_store = True
        return response

    @account_api.get("")
    def read_account():
        account = current_account()
        if account is None and "account_id" in session:
            return switch_account(None)
        return account_state(account)

    @account_api.post("/signup")
    def signup():
        payload = json_object()
        username, password = account_credentials(payload, minimum_length=8)
        account = accounts.create(username, password, *account_preferences(payload))
        if account is None:
            return error_response("이미 사용 중인 아이디예요.", 409)
        return switch_account(account, 201)

    @account_api.post("/login")
    def login():
        username, password = account_credentials(json_object(), minimum_length=1)
        account = accounts.authenticate(username, password)
        if account is None:
            return error_response("아이디 또는 비밀번호를 확인해 주세요.", 401)
        return switch_account(account)

    @account_api.post("/logout")
    def logout():
        json_object()
        return switch_account(None)

    @account_api.put("/preferences")
    def save_account_preferences():
        account_id = session.get("account_id")
        if type(account_id) is not int:
            return error_response("로그인한 뒤 다시 시도해 주세요.", 401)
        account = accounts.save_preferences(account_id, *account_preferences(json_object()))
        if account is None:
            session.clear()
            return error_response("로그인한 뒤 다시 시도해 주세요.", 401)
        return account_state(account)

    account_api.register_blueprint(demo_routes(accounts, catalog, json_object, InvalidInput))
    app.register_blueprint(account_api)
    return app


def run_local():
    import argparse
    from http.client import HTTPConnection, HTTPException
    import webbrowser
    from werkzeug.serving import make_server
    from services.local_menu_model import MODEL_NAME, running_menu_model

    parser = argparse.ArgumentParser(description="한입픽 로컬 시연 서버")
    parser.add_argument("--open", action=argparse.BooleanOptionalAction, default=False, help="기본 브라우저에서 한입픽 열기")
    parser.add_argument("--port", type=int, default=5081, help="로컬 서버 포트 (기본값 5081)")
    options = parser.parse_args()
    if not 1 <= options.port <= 65535:
        parser.error("포트는 1~65535 사이로 입력해 주세요.")
    host, port = "127.0.0.1", options.port
    url = f"http://{host}:{port}/"

    connection = HTTPConnection(host, port, timeout=3)
    try:
        connection.request("GET", "/api/health")
        response = connection.getresponse()
        existing = response.status == 200 and response.getheader("X-Hanip-Local") == "1"
    except ConnectionRefusedError:
        existing = False
    except (OSError, HTTPException):
        parser.exit(1, f"{port} 포트를 확인할 수 없습니다. 사용 중인 프로그램을 확인해 주세요.\n")
    else:
        if not existing:
            parser.exit(1, f"{port} 포트를 다른 서버가 사용하고 있습니다.\n")
    finally:
        connection.close()

    if existing:
        print(f"실행 중인 한입픽: {url}", flush=True)
        if options.open:
            webbrowser.open(url)
        return

    try:
        with running_menu_model(ROOT / ".hanip-runtime" / "llm") as suggest_menus:
            local_app = create_app(accounts_database=ROOT / "instance" / "accounts.sqlite3", suggest_menus=suggest_menus,
                                   session_cookie_name="hanip_pick_preview_session")

            @local_app.after_request
            def identify_local_server(response):
                if request.endpoint == "health":
                    response.headers["X-Hanip-Local"] = "1"
                return response

            with make_server(host, port, local_app, threaded=True) as server:
                if suggest_menus:
                    print(f"로컬 AI 검색: {MODEL_NAME}", flush=True)
                print(f"한입픽 {url}  (종료: Ctrl+C)", flush=True)
                if options.open:
                    webbrowser.open(url)
                server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    run_local()
else:
    app = create_app()
