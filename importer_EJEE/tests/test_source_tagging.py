import json
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace
from importer_EJEE.source_tagging import preserve, source_metadata


def test_original_tags_and_nonstandard_difficulty_survive_without_guessing():
    item = {'question_rows': [{'id': 42, 'tags': 'Thermal Physics, Pathfinder', 'difficulty': 'Olympiad', 'qtype': 'subjective'}],
            'original_ancestry': {'42': [{'id': 7, 'name': 'Conduction', 'level': 'topic'},
                                       {'id': 3, 'name': 'Heat Transfer', 'level': 'chapter'}]}}
    with sqlite3.connect(':memory:') as connection:
        connection.executescript("CREATE TABLE questions(id INTEGER PRIMARY KEY,difficulty TEXT);"
                                 "CREATE TABLE question_topics(question_id INTEGER,src TEXT);"
                                 "CREATE TABLE topic_classifications(question_id INTEGER);"
                                 "INSERT INTO questions VALUES(1,'Hard');"
                                 "INSERT INTO question_topics VALUES(1,'human');"
                                 "INSERT INTO question_topics VALUES(1,'auto');"
                                 "INSERT INTO topic_classifications VALUES(1);")
        expected = preserve(connection, 1, item)
        preserve(connection, 1, item)  # resume is idempotent
        saved = json.loads(connection.execute('SELECT metadata FROM ejee_source_tags').fetchone()[0])
        assert saved == expected == source_metadata(item)
        assert saved['resources'][0]['difficulty'] == 'Olympiad'
        assert saved['resources'][0]['ancestry'][1]['name'] == 'Heat Transfer'
        assert connection.execute('SELECT difficulty FROM questions').fetchone()[0] is None
        assert connection.execute('SELECT src FROM question_topics').fetchall() == [('human',)]
        assert connection.execute('SELECT count(*) FROM ejee_source_tags').fetchone()[0] == 1


def test_untagged_source_is_preserved_as_untagged():
    assert source_metadata({'question_rows': [{'id': 5}]})['resources'] == [
        {'id': 5, 'tags': None, 'difficulty': None, 'qtype': None, 'ancestry': []}]


def test_preserving_multiple_questions_uses_one_connection_without_nested_writer(tmp_path, monkeypatch):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import importer
    db = tmp_path / 'test.db'
    with sqlite3.connect(db) as c:
        c.executescript('CREATE TABLE questions(id INTEGER PRIMARY KEY,paper_id INTEGER,question_number TEXT,difficulty TEXT);'
                        'CREATE TABLE question_topics(question_id INTEGER,src TEXT);'
                        'CREATE TABLE topic_classifications(question_id INTEGER);'
                        "INSERT INTO questions VALUES(1,1,'1',NULL),(2,1,'2',NULL);")
    def forbidden(*a, **k):
        raise AssertionError('Nested database writer or AI request must not be used')
    monkeypatch.setitem(sys.modules, 'database', SimpleNamespace(get_connection=lambda:sqlite3.connect(db, timeout=.1),get_question_id=forbidden))
    monkeypatch.setitem(sys.modules, 'run_topics', SimpleNamespace(classify_question=forbidden))
    items=[{'number':str(n),'question_rows':[{'id':n,'difficulty':'Olympiad'}]} for n in (1,2)]
    importer.dump(tmp_path/'manifest.json',{'paper_id':1,'config':{},'items':items})
    importer.dump(tmp_path/'progress.json',{'questions':{'1':{'ok':True},'2':{'ok':True}},'node3':{}})
    importer.classify({},tmp_path)
    with sqlite3.connect(db, timeout=.1) as c:
        assert c.execute('SELECT count(*) FROM ejee_source_tags').fetchone()[0]==2
        c.execute("UPDATE questions SET difficulty='Easy'")  # no lingering write lock
    progress=json.loads((tmp_path/'progress.json').read_text(encoding='utf-8'))
    assert all(p['ok'] and p['mode']=='source' for p in progress['node3'].values())
