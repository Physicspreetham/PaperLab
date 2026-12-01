"""Preserve EJEE classifications verbatim without an AI request."""
import json


def source_metadata(item):
    rows = item.get('question_rows', [])
    ancestry = item.get('original_ancestry', {})
    return {'resources': [{'id': row['id'], 'tags': row.get('tags'),
                           'difficulty': row.get('difficulty'), 'qtype': row.get('qtype'),
                           'ancestry': ancestry.get(str(row['id']), [])} for row in rows]}


def ensure_table(connection):
    connection.execute('CREATE TABLE IF NOT EXISTS ejee_source_tags ('
                       'question_id INTEGER PRIMARY KEY REFERENCES questions(id) ON DELETE CASCADE,'
                       'metadata TEXT NOT NULL)')


def preserve(connection, question_id, item):
    metadata = source_metadata(item)
    ensure_table(connection)
    connection.execute('INSERT INTO ejee_source_tags VALUES (?,?) ON CONFLICT(question_id) '
                       'DO UPDATE SET metadata=excluded.metadata', (question_id, json.dumps(metadata, ensure_ascii=False)))
    # Remove only obsolete AI assignments; retain any explicit human edits.
    connection.execute("DELETE FROM question_topics WHERE question_id=? AND src='auto'", (question_id,))
    connection.execute('DELETE FROM topic_classifications WHERE question_id=?', (question_id,))
    difficulty = next((r['difficulty'] for r in metadata['resources'] if r['difficulty']), None)
    connection.execute('UPDATE questions SET difficulty=? WHERE id=?',
                       (difficulty if difficulty in ('Easy', 'Medium', 'Hard') else None, question_id))
    return metadata
