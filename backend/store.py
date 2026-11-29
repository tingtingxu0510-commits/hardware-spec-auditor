import json
import sqlite3
import uuid
from pathlib import Path
from contextlib import contextmanager

class Store:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = self.root / 'metadata.sqlite3'
        with self.connect() as db:
            db.executescript('''
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS documents (
              id TEXT PRIMARY KEY, product TEXT, version TEXT, type TEXT,
              name TEXT, digest TEXT, active INTEGER, text TEXT, chunks TEXT,
              UNIQUE(product,version,type,digest));
            CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, product TEXT, version TEXT, data TEXT);
            CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, status TEXT, data TEXT);
            CREATE TABLE IF NOT EXISTS comparisons (id TEXT PRIMARY KEY, data TEXT);
            ''')

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def documents(self, product=None, version=None, active_only=False):
        query, args = 'SELECT * FROM documents WHERE 1=1', []
        for col, value in [('product', product), ('version', version)]:
            if value is not None:
                query += f' AND {col}=?'
                args.append(value)
        if active_only:
            query += ' AND active=1'
        with self.connect() as db:
            rows = [dict(r) for r in db.execute(query + ' ORDER BY rowid', args)]
        for r in rows:
            r['chunks'] = json.loads(r['chunks'])
        return rows

    def save(self, table, data, product=None, version=None):
        assert table in ('runs', 'comparisons')
        data.setdefault('id', uuid.uuid4().hex)
        with self.connect() as db:
            if table == 'runs':
                db.execute('INSERT INTO runs VALUES (?,?,?,?)', (data['id'], product, version, json.dumps(data, ensure_ascii=False)))
            else:
                db.execute('INSERT INTO comparisons VALUES (?,?)', (data['id'], json.dumps(data, ensure_ascii=False)))
        return data

    def all(self, table):
        assert table in ('runs', 'comparisons', 'jobs')
        with self.connect() as db:
            return [json.loads(r['data']) for r in db.execute(f'SELECT data FROM {table} ORDER BY rowid')]

    def job(self, data):
        with self.connect() as db:
            db.execute('INSERT OR REPLACE INTO jobs VALUES (?,?,?)', (data['id'], data['status'], json.dumps(data, ensure_ascii=False)))
