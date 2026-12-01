"""Search also returns questions imported from EJEE (separate library database)."""
import pytest
from fastapi.testclient import TestClient

from importer_EJEE import library_store
from tests.test_merge_collections import _collection


@pytest.fixture
def client(tmp_db, tmp_outputs, tmp_path, monkeypatch):
    monkeypatch.setattr(library_store, '_ready', set())
    root = library_store.store()['root']
    _collection(1, [(str(i), 'A book', f'Q{i}', 1, i, f'k{i}') for i in range(1, 6)], root)
    from backend.main import app
    from backend.routers import search
    search.bump_search_version()  # facets are cached per process
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c
    search.bump_search_version()


def test_search_includes_ejee_questions_and_pages_through_them(client):
    first = client.get('/api/search?limit=2').json()
    assert first['total'] == 5 and len(first['items']) == 2 and first['hasMore']
    assert all(item['library'] == 'ejee' and item['paperId'] == 1 for item in first['items'])
    assert first['items'][0]['paper']['exam'] == 'EJEE collection'
    assert first['items'][0]['preview'] == 'Q 1-1'
    seen = [i['number'] for i in first['items']]
    cursor = first['nextCursor']
    while cursor:
        page = client.get('/api/search', params={'limit': 2, 'cursor': cursor}).json()
        seen += [i['number'] for i in page['items']]
        cursor = page['nextCursor']
    assert seen == ['1', '2', '3', '4', '5']  # each exactly once, in order


def test_search_filters_apply_to_ejee_questions(client):
    assert client.get('/api/search?exam=EJEE%20collection').json()['total'] == 5
    assert client.get('/api/search?exam=NEET').json()['total'] == 0
    assert client.get('/api/search?year=2024').json()['total'] == 0  # EJEE questions carry no year


def test_facets_count_ejee_questions(client):
    facets = client.get('/api/search/facets').json()
    assert {'value': 'EJEE collection', 'count': 5} in facets['exams']


def test_search_without_a_library_never_creates_one(tmp_db, tmp_outputs, tmp_path):
    from backend.main import app
    with TestClient(app, raise_server_exceptions=False) as c:
        assert c.get('/api/search').json()['total'] == 0
    assert not (tmp_path / 'ejee_library').exists()


def test_word_search_covers_ejee_question_text(client):
    hit = client.get('/api/search', params={'q': '1-3'}).json()
    assert hit['total'] == 1 and hit['items'][0]['number'] == '3'
    assert client.get('/api/search', params={'q': 'nothing here'}).json()['total'] == 0
