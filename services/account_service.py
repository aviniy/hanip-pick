from contextlib import closing, contextmanager
from pathlib import Path
import secrets
import sqlite3

from werkzeug.security import check_password_hash, generate_password_hash


class AccountStore:
    placeholder = "%s"

    @contextmanager
    def statements(self):
        with self.connect() as db, db:
            def execute(sql, parameters=()):
                return db.execute(sql.replace("%s", self.placeholder), parameters)
            yield execute

    def fetch_one(self, sql, parameters):
        with self.statements() as execute:
            return execute(sql, parameters).fetchone()

    def __init__(self):
        self.dummy_hash = generate_password_hash(secrets.token_urlsafe(32), method="scrypt")

    def get(self, account_id):
        return self.fetch_one(
            "SELECT id, username, preference, region, taste_choices FROM accounts WHERE id = %s", (account_id,),
        )

    def create(self, username, password, preference, region, choices=None):
        password_hash = generate_password_hash(password, method="scrypt")
        return self.fetch_one("""
            INSERT INTO accounts (username, password_hash, preference, region, taste_choices) VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT(username) DO NOTHING RETURNING id, username, preference, region, taste_choices
        """, (username, password_hash, preference, region, choices or "{}"))

    def authenticate(self, username, password):
        account = self.fetch_one("""
            SELECT id, username, password_hash, preference, region, taste_choices FROM accounts WHERE username = %s
        """, (username,))
        password_hash = account["password_hash"] if account else self.dummy_hash
        if check_password_hash(password_hash, password) and account:
            return {field: account[field] for field in ("id", "username", "preference", "region", "taste_choices")}
        return None

    def save_preferences(self, account_id, preference, region, choices=None):
        return self.fetch_one("""
            UPDATE accounts SET preference = %s, region = %s, taste_choices = COALESCE(%s, taste_choices) WHERE id = %s
            RETURNING id, username, preference, region, taste_choices
        """, (preference, region, choices, account_id))


class Accounts(AccountStore):
    placeholder = "?"

    def __init__(self, path):
        super().__init__()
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
            columns = {row["name"] for row in db.execute("PRAGMA table_info(accounts)")}
            if "taste_choices" not in columns:
                db.execute("ALTER TABLE accounts ADD COLUMN taste_choices TEXT NOT NULL DEFAULT '{}'")
            row = db.execute("SELECT session_key FROM account_config WHERE id = 1").fetchone()
            if row is None:
                self.signing_key = secrets.token_bytes(32)
                db.execute("INSERT INTO account_config (id, session_key) VALUES (1, ?)", (self.signing_key,))
            else:
                self.signing_key = row["session_key"]
            for statement in Path(__file__).with_name("demo.sql").read_text(encoding="utf-8").split(";"):
                if statement.strip():
                    db.execute(statement)

    def connect(self):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        return closing(db)
