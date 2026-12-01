import certifi
import psycopg
from psycopg.rows import dict_row

from services.account_service import AccountStore


class PostgresAccounts(AccountStore):
    def __init__(self, url):
        super().__init__()
        self.url = url

    def fetch_one(self, sql, parameters):
        with psycopg.connect(
            self.url, connect_timeout=10, row_factory=dict_row,
            sslmode="verify-full", sslrootcert=certifi.where(),
        ) as db:
            return db.execute(sql, parameters).fetchone()
