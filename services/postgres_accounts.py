import certifi
from contextlib import closing
import psycopg
from psycopg.rows import dict_row

from services.account_service import AccountStore


class PostgresAccounts(AccountStore):
    def __init__(self, url):
        super().__init__()
        self.url = url

    def connect(self):
        return closing(psycopg.connect(
            self.url, connect_timeout=10, row_factory=dict_row,
            sslmode="verify-full", sslrootcert=certifi.where(),
        ))
