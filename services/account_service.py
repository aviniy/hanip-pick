from contextlib import closing
from pathlib import Path
import secrets
import sqlite3

from werkzeug.security import check_password_hash, generate_password_hash


class Accounts:
    def __init__(self, path):
        self.path = Path(path).resolve()
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with self.connect() as db, db:
            # 동시 실행에서도 첫 초기화가 만든 서명 키를 모두 사용한다.
            db.execute("BEGIN IMMEDIATE")
            db.execute("""
                CREATE TABLE IF NOT EXISTS accounts (
                    id INTEGER PRIMARY KEY,
                    username TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL,
                    preference TEXT NOT NULL,
                    region TEXT NOT NULL
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS account_config (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    session_key BLOB NOT NULL
                )
            """)
            row = db.execute("SELECT session_key FROM account_config WHERE id = 1").fetchone()
            if row is None:
                self.signing_key = secrets.token_bytes(32)
                db.execute("INSERT INTO account_config (id, session_key) VALUES (1, ?)", (self.signing_key,))
            else:
                self.signing_key = row["session_key"]
        self.dummy_hash = generate_password_hash(secrets.token_urlsafe(32), method="scrypt")

    def connect(self):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        return closing(db)

    def get(self, account_id):
        with self.connect() as db:
            return db.execute(
                "SELECT id, username, preference, region FROM accounts WHERE id = ?", (account_id,),
            ).fetchone()

    def create(self, username, password, preference, region):
        password_hash = generate_password_hash(password, method="scrypt")
        with self.connect() as db, db:
            result = db.execute("""
                INSERT INTO accounts (username, password_hash, preference, region)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(username) DO NOTHING
            """, (username, password_hash, preference, region))
            if result.rowcount == 0:
                return None
            return {"id": result.lastrowid, "username": username, "preference": preference, "region": region}

    def authenticate(self, username, password):
        with self.connect() as db:
            account = db.execute("""
                SELECT id, username, password_hash, preference, region FROM accounts WHERE username = ?
            """, (username,)).fetchone()
        # 없는 계정도 같은 방식으로 비밀번호를 검사한 뒤 로그인 실패를 반환한다.
        password_hash = account["password_hash"] if account else self.dummy_hash
        if check_password_hash(password_hash, password) and account:
            return {field: account[field] for field in ("id", "username", "preference", "region")}
        return None

    def save_preferences(self, account_id, preference, region):
        with self.connect() as db, db:
            db.execute("UPDATE accounts SET preference = ?, region = ? WHERE id = ?", (preference, region, account_id))
            return db.execute(
                "SELECT id, username, preference, region FROM accounts WHERE id = ?", (account_id,),
            ).fetchone()
