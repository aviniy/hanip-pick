from contextlib import closing
import sqlite3

import pytest
from werkzeug.security import check_password_hash

from app import create_app


ACCOUNT_URL = "/api/account"
COOKIE_NAME = "hanip_pick_session"
FIXTURE_PASSWORD = "fixture-password-27"
OTHER_PASSWORD = "fixture-other-password-28"


@pytest.fixture
def accounts_database(tmp_path):
    return tmp_path / "accounts.sqlite3"


@pytest.fixture
def account_app(accounts_database):
    return create_app(accounts_database=accounts_database)


@pytest.fixture
def client(account_app):
    return account_app.test_client()


def read_state(response, status=200):
    assert response.status_code == status
    body = response.get_json()
    assert body["success"] is True
    assert "account" in body
    assert isinstance(body["csrf_token"], str) and body["csrf_token"]
    return body


def account_state(client):
    return read_state(client.get(ACCOUNT_URL))


def mutate(client, path, token, payload, method="POST"):
    headers = {} if token is None else {"X-CSRF-Token": token}
    return client.open(ACCOUNT_URL + path, method=method, json=payload, headers=headers)


def signup(client, username="fixture_user", password=FIXTURE_PASSWORD, **preferences):
    token = account_state(client)["csrf_token"]
    response = mutate(client, "/signup", token, {
        "username": username, "password": password, **preferences,
    })
    return read_state(response, status=201)


def test_signup_logout_and_login_rotate_tokens_and_keep_session(client, account_app):
    guest = account_state(client)
    assert guest["account"] is None
    signed_up = mutate(client, "/signup", guest["csrf_token"], {
        "username": "  Fixture_User  ",
        "password": FIXTURE_PASSWORD,
        "preference": "  제육볶음   만 원 이하 ",
        "region": "서울",
    })
    account = {"username": "fixture_user", "preference": "제육볶음 만 원 이하", "region": "서울"}
    authenticated = read_state(signed_up, status=201)
    assert authenticated["account"] == account
    assert authenticated["csrf_token"] != guest["csrf_token"]
    cookies = signed_up.headers.getlist("Set-Cookie")
    assert any(cookie.startswith(COOKIE_NAME + "=") and "HttpOnly" in cookie
               and "SameSite=Lax" in cookie for cookie in cookies)
    assert account_state(client) == authenticated
    assert account_state(account_app.test_client())["account"] is None

    logged_out = read_state(mutate(client, "/logout", authenticated["csrf_token"], {}))
    assert logged_out["account"] is None
    assert logged_out["csrf_token"] != authenticated["csrf_token"]
    assert account_state(client) == logged_out

    logged_in = read_state(mutate(client, "/login", logged_out["csrf_token"], {
        "username": "FIXTURE_USER", "password": FIXTURE_PASSWORD,
    }))
    assert logged_in["account"] == account
    assert logged_in["csrf_token"] != logged_out["csrf_token"]


def test_bad_credentials_do_not_sign_in_or_reveal_existing_names(client, account_app):
    signup(account_app.test_client())
    guest = account_state(client)
    responses = [
        mutate(client, "/login", guest["csrf_token"], {
            "username": username, "password": OTHER_PASSWORD,
        })
        for username in ("fixture_user", "missing_user")
    ]
    assert [response.status_code for response in responses] == [401, 401]
    assert responses[0].get_json() == responses[1].get_json()
    assert account_state(client)["account"] is None


def test_duplicate_normalized_username_cannot_replace_account(client, account_app):
    original = signup(client, username="Fixture_User", region="서울")
    second = account_app.test_client()
    token = account_state(second)["csrf_token"]
    duplicate = mutate(second, "/signup", token, {
        "username": "  FIXTURE_USER  ", "password": OTHER_PASSWORD, "region": "부산",
    })
    assert duplicate.status_code == 409
    assert account_state(second)["account"] is None
    assert account_state(client)["account"] == original["account"]
    logged_in = read_state(mutate(second, "/login", token, {
        "username": "fixture_user", "password": FIXTURE_PASSWORD,
    }))
    assert logged_in["account"] == original["account"]


def test_missing_tampered_other_session_and_stale_tokens_are_rejected(client, account_app):
    guest_token = account_state(client)["csrf_token"]
    other_token = account_state(account_app.test_client())["csrf_token"]
    signup_payload = {"username": "fixture_user", "password": FIXTURE_PASSWORD}
    for rejected_token in (None, "invalid-token", other_token):
        assert mutate(client, "/signup", rejected_token, signup_payload).status_code == 403
    signed_in = read_state(mutate(client, "/signup", guest_token, signup_payload), status=201)
    assert mutate(client, "/logout", guest_token, {}).status_code == 403
    assert mutate(client, "/preferences", "invalid-token", {
        "preference": "변경", "region": "부산",
    }, method="PUT").status_code == 403
    assert account_state(client) == signed_in

    logged_out = read_state(mutate(client, "/logout", signed_in["csrf_token"], {}))
    assert logged_out["account"] is None
    assert mutate(client, "/login", signed_in["csrf_token"], signup_payload).status_code == 403


def test_preferences_are_owned_by_signed_in_account(client, account_app):
    first = signup(client, preference="제육볶음", region="서울")
    guest = account_app.test_client()
    guest_token = account_state(guest)["csrf_token"]
    payload = {"preference": "국물 요리", "region": "부산"}
    assert mutate(guest, "/preferences", guest_token, payload, method="PUT").status_code == 401

    second = signup(guest, username="another_fixture", preference="치킨", region="대구")
    changed = read_state(mutate(guest, "/preferences", second["csrf_token"], payload, method="PUT"))
    assert changed["account"] == {"username": "another_fixture", **payload}
    assert account_state(guest)["account"] == changed["account"]
    assert account_state(client)["account"] == first["account"]


@pytest.mark.parametrize("invalid_field", [
    {"username": []},
    {"username": " "},
    {"username": "two words"},
    {"username": "a" * 25},
    {"password": 12345678},
    {"password": "short"},
    {"preference": "가" * 101},
    {"preference": ["국물"]},
    {"region": "지역_없음"},
])
def test_signup_rejects_invalid_input_without_creating_account(client, invalid_field):
    token = account_state(client)["csrf_token"]
    valid = {"username": "fixture_user", "password": FIXTURE_PASSWORD}
    response = mutate(client, "/signup", token, {**valid, **invalid_field})
    assert response.status_code == 400
    assert response.get_json()["success"] is False
    assert account_state(client)["account"] is None


def test_invalid_preferences_leave_saved_values_intact(client):
    original = signup(client, preference="제육볶음", region="서울")
    token = original["csrf_token"]
    assert mutate(client, "/preferences", token, {
        "preference": "잘못 저장하면 안 돼", "region": "지역_없음",
    }, method="PUT").status_code == 400
    assert account_state(client)["account"] == original["account"]
    cleared = read_state(mutate(client, "/preferences", token, {
        "preference": None, "region": None,
    }, method="PUT"))
    assert cleared["account"] == {"username": "fixture_user", "preference": "", "region": ""}


def test_account_routes_reject_bad_request_bodies(client):
    token = account_state(client)["csrf_token"]
    headers = {"X-CSRF-Token": token}
    assert client.post(ACCOUNT_URL + "/signup", headers=headers, data="not-json").status_code == 415
    assert client.post(ACCOUNT_URL + "/signup", headers=headers, data="{",
                       content_type="application/json").status_code == 400
    assert mutate(client, "/signup", token, []).status_code == 400
    assert account_state(client)["account"] is None


def test_password_hashing_and_persistence_across_app_instances(client, accounts_database):
    state = signup(client)
    account = {"username": "fixture_user", "preference": "매운 고기", "region": "부산"}
    changed = read_state(mutate(client, "/preferences", state["csrf_token"], {
        "preference": account["preference"], "region": account["region"],
    }, method="PUT"))
    assert changed["account"] == account

    with closing(sqlite3.connect(accounts_database.as_uri() + "?mode=ro", uri=True)) as db:
        (password_hash,) = db.execute(
            "SELECT password_hash FROM accounts WHERE username = ?",
            (account["username"],),
        ).fetchone()
    assert password_hash != FIXTURE_PASSWORD
    assert check_password_hash(password_hash, FIXTURE_PASSWORD)
    assert not check_password_hash(password_hash, OTHER_PASSWORD)

    restarted = create_app(accounts_database=accounts_database)
    old_cookie = client.get_cookie(COOKIE_NAME)
    resumed = restarted.test_client()
    resumed.set_cookie(COOKIE_NAME, old_cookie.value)
    assert account_state(resumed)["account"] == account

    fresh = restarted.test_client()
    guest = account_state(fresh)
    assert guest["account"] is None
    login = read_state(mutate(fresh, "/login", guest["csrf_token"], {
        "username": account["username"], "password": FIXTURE_PASSWORD,
    }))
    assert login["account"] == account


def test_guest_catalog_and_recommendations_need_no_account(client):
    assert client.get("/").status_code == 200
    assert client.get("/api/restaurants", query_string={"region": "부산"}).get_json()["restaurants"]
    result = client.post("/api/recommend", json={"query": "제육볶음", "region": "부산"})
    assert result.status_code == 200
    assert result.get_json()["results"]
    assert account_state(client)["account"] is None


def test_grouped_choices_survive_login_edits_and_older_clients(client):
    choices = {"cuisine": ["한식", "일식"], "flavor": ["담백한 맛"], "aroma": ["마늘향", "들깨향"]}
    state = signup(client, choices=choices, region="서울")
    assert state["account"]["choices"] == choices
    assert set(state["choice_options"]) == {"cuisine", "flavor", "aroma"}
    guest = read_state(mutate(client, "/logout", state["csrf_token"], {}))
    signed_in = read_state(mutate(client, "/login", guest["csrf_token"], {
        "username": "fixture_user", "password": FIXTURE_PASSWORD,
    }))
    assert signed_in["account"]["choices"] == choices
    token = signed_in["csrf_token"]
    legacy_save = read_state(mutate(client, "/preferences", token, {"region": "부산"}, method="PUT"))
    assert legacy_save["account"]["choices"] == choices
    for invalid in ({"aroma": ["x"]}, {"other": []}, {"flavor": "매콤한 맛"}, None):
        assert mutate(client, "/preferences", token, {"choices": invalid}, method="PUT").status_code == 400
    cleared = read_state(mutate(client, "/preferences", token, {"choices": {}}, method="PUT"))
    assert not cleared["account"].get("choices")


def test_existing_account_database_gains_choices_without_losing_preferences(accounts_database):
    with closing(sqlite3.connect(accounts_database)) as db, db:
        db.execute("CREATE TABLE accounts (id INTEGER PRIMARY KEY, username TEXT UNIQUE, password_hash TEXT, preference TEXT, region TEXT)")
        db.execute("INSERT INTO accounts VALUES (1, 'existing', 'fixture', '새우 제외', '대구')")
    create_app(accounts_database=accounts_database)
    with closing(sqlite3.connect(accounts_database)) as db:
        assert db.execute("SELECT preference, region, taste_choices FROM accounts").fetchone() == ("새우 제외", "대구", "{}")
