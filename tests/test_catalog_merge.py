from contextlib import closing
import sqlite3

import pytest

from import_catalog import SCHEMA, save_store
from merge_catalog import merge_files


def make_db(path, rows):
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript(SCHEMA)
        for key, name, address, minimum, menus in rows:
            pos = db.execute("SELECT COUNT(*)+1 FROM stores").fetchone()[0]
            save_store(db, "한식", (key, name, address, "서울", None, None, minimum, pos),
                       [(item, f"{amount:,}원", amount) for item, amount in menus])


def test_merge_preserves_ids_prices_and_repeats(tmp_path):
    base, incoming = tmp_path / "base", tmp_path / "incoming"
    make_db(base, [("old", "시장국수", "서울 마포구 시장길 2-1", 13000, [("국수", 6500)])])
    with closing(sqlite3.connect(base)) as db, db:
        db.execute("INSERT INTO delivery_sources VALUES ('old','배달','menu',NULL,'2026-01-01',NULL)")
    make_db(incoming, [
        ("alias", "시장 국수", "서울특별시 마포구 시장길 2-1", None, [("국수", 7000), ("만두", 5000)]),
        ("branch", "시장국수", "서울 마포구 시장길 21", None, [("국수", 8000), ("국수", 8000)]),
    ])
    for _ in range(2):
        assert merge_files(base, incoming) == (2, 3, 1)
        with closing(sqlite3.connect(base)) as db:
            assert db.execute("SELECT id,minimum_order_won FROM stores ORDER BY source_position").fetchall() == [
                ("old", 13000), ("branch", 10000)
            ]
            assert db.execute("SELECT store_id,position,label,lowest_won FROM menus ORDER BY 1,2").fetchall() == [
                ("branch", 1, "국수", 8000), ("old", 1, "국수", 6500), ("old", 2, "만두", 5000)
            ]
            assert db.execute("SELECT count(*) FROM delivery_sources").fetchone() == (1,)


def test_id_conflict_keeps_original_database(tmp_path):
    base, incoming = tmp_path / "base", tmp_path / "incoming"
    make_db(base, [("id", "원조식당", "서울 종로구 시장길 7", None, [])])
    make_db(incoming, [("id", "다른식당", "서울 종로구 시장길 9", 15000, [])])
    before = base.read_bytes()
    with pytest.raises(ValueError, match="Conflicting store ID"):
        merge_files(base, incoming)
    assert base.read_bytes() == before
