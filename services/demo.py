from datetime import datetime, timedelta, timezone
import json
import re
import time

from flask import Blueprint, jsonify, session

from services.recommendation_service import dish_group, menu_is_orderable


def korea_day():
    return datetime.now(timezone(timedelta(hours=9))).date().isoformat()


def today_passes(execute, user_id):
    rows = execute("SELECT dish FROM daily_menu_passes WHERE account_id=%s AND pass_day=%s ORDER BY dish",
                   (user_id, korea_day())).fetchall()
    return [row["dish"] for row in rows]


def receipt(row):
    result = dict(row)
    result.pop("account_id")
    result["lines"] = json.loads(result["lines"])
    return result


def remember_dishes(execute, user, names):
    groups = sorted({dish_group(name, "") for name in names})
    if groups:
        values = ",".join("(%s,%s)" for _ in groups)
        params = [value for dish in groups for value in (user, dish)]
        execute(f"INSERT INTO repeat_dishes(account_id,dish) VALUES {values} ON CONFLICT(account_id,dish) DO NOTHING", params)


def repeats_enabled(execute, user):
    row = execute("SELECT enabled FROM repeat_settings WHERE account_id=%s", (user,)).fetchone()
    if row:
        return bool(row["enabled"])
    created = execute("""INSERT INTO repeat_settings VALUES (%s,1) ON CONFLICT(account_id) DO NOTHING
                         RETURNING enabled""", (user,)).fetchone()
    if created:
        # 기존 계정은 현재 주문 내역에 보이는 메뉴로 한 번만 시작한다.
        history = execute("""SELECT lines FROM demo_orders WHERE account_id=%s
                             ORDER BY created_at DESC, order_id DESC LIMIT 20""", (user,)).fetchall()
        remember_dishes(execute, user, (line["name"] for order in history for line in json.loads(order["lines"])))
        return True
    return bool(execute("SELECT enabled FROM repeat_settings WHERE account_id=%s", (user,)).fetchone()["enabled"])


def repeat_state(execute, user):
    enabled = repeats_enabled(execute, user)
    rows = execute("SELECT dish FROM repeat_dishes WHERE account_id=%s ORDER BY dish", (user,)).fetchall()
    return {"enabled": enabled, "dishes": [r["dish"] for r in rows]}


def demo_routes(accounts, catalog, json_object, invalid):
    api = Blueprint("demo", __name__)

    @api.before_request
    def require_account():
        if type(session.get("account_id")) is not int:
            return jsonify(success=False, error="로그인 후 이용해 주세요."), 401

    def get_store(payload):
        store_id = payload.get("store_id")
        rows = catalog.restaurants(restaurant_id=store_id) if isinstance(store_id, str) and 0 < len(store_id) <= 160 else []
        if not rows:
            raise invalid("가게 정보를 확인해 주세요.")
        return rows[0]

    @api.get("/library")
    def library():
        user = session["account_id"]
        with accounts.statements() as execute:
            favorites = execute("SELECT store_id FROM favorite_stores WHERE account_id=%s ORDER BY store_id", (user,)).fetchall()
            address = execute("SELECT address FROM demo_addresses WHERE account_id=%s", (user,)).fetchone()
            orders = execute("SELECT * FROM demo_orders WHERE account_id=%s ORDER BY created_at DESC, order_id DESC LIMIT 20", (user,)).fetchall()
            return jsonify(favorites=[r["store_id"] for r in favorites], address=address["address"] if address else "",
                           orders=[receipt(r) for r in orders], passes=today_passes(execute, user), day=korea_day(),
                           repeat=repeat_state(execute, user), server_time=int(time.time() * 1000))

    @api.put("/repeat-filter")
    def edit_repeats():
        data = json_object()
        user = session["account_id"]
        with accounts.statements() as execute:
            repeats_enabled(execute, user)
            if set(data) == {"enabled"} and type(data["enabled"]) is bool:
                execute("UPDATE repeat_settings SET enabled=%s WHERE account_id=%s", (int(data["enabled"]), user))
            elif set(data) == {"restore"} and isinstance(data["restore"], str) and 0 < len(data["restore"]) <= 500:
                execute("DELETE FROM repeat_dishes WHERE account_id=%s AND dish=%s", (user, data["restore"]))
            else:
                raise invalid("추천에서 제외할 메뉴 설정을 확인해 주세요.")
            return jsonify(repeat=repeat_state(execute, user))

    @api.put("/favorite")
    def favorite():
        data = json_object()
        store = get_store(data)
        value = data.get("saved")
        if type(value) is not bool:
            raise invalid("찜 여부를 선택해 주세요.")
        with accounts.statements() as execute:
            params = (session["account_id"], store["id"])
            if value:
                execute("INSERT INTO favorite_stores VALUES (%s,%s) ON CONFLICT(account_id,store_id) DO NOTHING", params)
            else:
                execute("DELETE FROM favorite_stores WHERE account_id=%s AND store_id=%s", params)
        return jsonify(saved=value)

    @api.put("/pass")
    def pass_menu():
        data = json_object()
        user = session["account_id"]
        with accounts.statements() as execute:
            if "restore" in data:
                dish = data["restore"]
                if not isinstance(dish, str) or len(dish) > 500:
                    raise invalid("다시 볼 메뉴를 확인해 주세요.")
                execute("DELETE FROM daily_menu_passes WHERE account_id=%s AND dish=%s AND pass_day=%s", (user, dish, korea_day()))
            else:
                store = get_store(data)
                menu = next((m for m in store["menus"] if m["menu_id"] == data.get("menu_id")), None)
                if not menu:
                    raise invalid("건너뛸 메뉴를 확인해 주세요.")
                dish = dish_group(menu["label"], store["category"])
                execute("""INSERT INTO daily_menu_passes VALUES (%s,%s,%s)
                           ON CONFLICT(account_id,dish) DO UPDATE SET pass_day=excluded.pass_day""", (user, dish, korea_day()))
            return jsonify(passes=today_passes(execute, user), day=korea_day())

    @api.put("/address")
    def address():
        value = json_object().get("address")
        if not isinstance(value, str) or len(value) > 150 or (value and not value.isprintable()):
            raise invalid("주소를 150자 이내로 입력해 주세요.")
        value = value.strip()
        with accounts.statements() as execute:
            execute("""INSERT INTO demo_addresses VALUES (%s,%s) ON CONFLICT(account_id)
                       DO UPDATE SET address=excluded.address""", (session["account_id"], value))
        return jsonify(address=value)

    @api.post("/orders")
    def order():
        data = json_object()
        user = session["account_id"]
        token = data.get("order_id")
        if not isinstance(token, str) or not re.fullmatch(r"[a-f0-9]{32}", token):
            raise invalid("주문 번호를 확인해 주세요.")
        requested = data.get("quantities")
        if not isinstance(requested, dict) or not 1 <= len(requested) <= 40 or any(
            type(q) is not int or not 1 <= q <= 20 for q in requested.values()
        ):
            raise invalid("메뉴와 수량을 확인해 주세요.")

        with accounts.statements() as execute:
            def existing():
                return execute("SELECT * FROM demo_orders WHERE account_id=%s AND order_id=%s", (user, token)).fetchone()

            row = existing()
            if not row:
                store = get_store(data)
                lines = [{"menu_id": m["menu_id"], "name": m["label"], "unit_price": m["lowest"],
                          "quantity": requested[m["menu_id"]]} for m in store["menus"]
                         if m["menu_id"] in requested and menu_is_orderable(m)]
                if len(lines) != len(requested):
                    raise invalid("이 가게에서 가격이 확인된 메뉴를 골라 주세요.")
                total = sum(m["unit_price"] * m["quantity"] for m in lines)
                if store["minimum"] and total < store["minimum"]:
                    raise invalid(f"최소 주문금액 {store['minimum']:,}원을 채워 주세요.")
                addr = execute("SELECT address FROM demo_addresses WHERE account_id=%s", (user,)).fetchone()
                if not addr or not addr["address"]:
                    raise invalid("배달 주소를 먼저 저장해 주세요.")
                if addr["address"] != data.get("address"):
                    raise invalid("배달 주소가 바뀌었어요. 주소를 다시 확인해 주세요.")
                track = repeats_enabled(execute, user)
                inserted = execute("""INSERT INTO demo_orders (account_id,order_id,store_id,store_name,address,lines,total,created_at)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(account_id,order_id) DO NOTHING RETURNING order_id""",
                        (user, token, store["id"], store["name"], addr["address"], json.dumps(lines, ensure_ascii=False),
                         total, int(time.time() * 1000))).fetchone()
                if inserted and track:
                    remember_dishes(execute, user, (line["name"] for line in lines))
                row = existing()
            result = receipt(row)
            if result["store_id"] != data.get("store_id") or result["address"] != data.get("address") or requested != {
                m["menu_id"]: m["quantity"] for m in result["lines"]
            }:
                return jsonify(error="다른 주문에서 이미 사용한 번호예요."), 409
            return jsonify(order=result, repeat=repeat_state(execute, user))

    return api
