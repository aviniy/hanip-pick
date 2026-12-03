import sqlite3

from import_catalog import SCHEMA, save_store
from services.catalog_search import CANDIDATE_LIMIT, SMALL_CATALOG
from services.database_service import Catalog
from services.recommendation_service import recommend


def test_large_catalog_searches_late_menu_store_and_price(tmp_path):
    path = tmp_path / 'catalog.sqlite3'
    with sqlite3.connect(path) as db:
        db.executescript(SCHEMA)
        for index in range(SMALL_CATALOG + 1):
            save_store(db, '한식', (str(index), '구내식당', '', '서울', None, None, 14000, index),
                       [('점심 정식', '14,000원', 14000)])
        target = ('late', '달무리식당', '', '서울', None, None, 10000, SMALL_CATALOG + 2)
        save_store(db, '한식', target, [('오미자 화채', '10,000원', 10000)])
        db.execute("INSERT INTO delivery_sources VALUES ('late', '배달', '', '', '', '')")
        save_store(db, '한식', ('other', '달무리식당', '', '부산', None, None, 3000, 0),
                   [('오미자 화채', '3,000원', 3000)])

    catalog = Catalog(path)
    for query in ('오미자화채', '달무리 식당'):
        found = recommend(catalog, query, '서울')
        assert found['selection_limited']
        ids = {r['restaurant_id'] for r in found['results']} | {r['restaurant']['id'] for r in found['unavailable']}
        assert ids == {'late'}
    cheap = recommend(catalog, '싼거', '서울')
    assert cheap['results'][0]['restaurant_id'] == 'late'
    assert len(cheap['results']) <= CANDIDATE_LIMIT
    verified = recommend(catalog, None, '서울', verified_only=True)
    assert [store['restaurant_id'] for store in verified['results']] == ['late']
