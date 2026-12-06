"""Durable hosted state. PostgreSQL in production, SQLite for offline tests only."""
import json
import os
import sqlite3
import time
import threading
from contextlib import contextmanager
from urllib.parse import urlsplit,urlunsplit,parse_qsl,urlencode

SCHEMA = [
    'CREATE TABLE IF NOT EXISTS pulse_users (username TEXT PRIMARY KEY, password TEXT NOT NULL, role TEXT NOT NULL, agent TEXT, active INTEGER NOT NULL, must_change INTEGER NOT NULL)',
    'CREATE TABLE IF NOT EXISTS pulse_sessions (token TEXT PRIMARY KEY, username TEXT NOT NULL, csrf TEXT NOT NULL, expires BIGINT NOT NULL)',
    'CREATE TABLE IF NOT EXISTS pulse_attempts (bucket TEXT PRIMARY KEY, count INTEGER NOT NULL, until_time BIGINT NOT NULL)',
    'CREATE TABLE IF NOT EXISTS pulse_cache (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated BIGINT NOT NULL)',
    'CREATE TABLE IF NOT EXISTS pulse_jobs (id TEXT PRIMARY KEY, kind TEXT NOT NULL, body TEXT NOT NULL, state TEXT NOT NULL, result TEXT, actor TEXT NOT NULL, created BIGINT NOT NULL, expires BIGINT NOT NULL, claimed BIGINT)',
    'CREATE TABLE IF NOT EXISTS pulse_workers (token TEXT PRIMARY KEY, created BIGINT NOT NULL)',
]
_schema_ready=set()
_schema_lock=threading.RLock()

def postgres_url(value):
    if value and '.supabase.' in value:
        parts=urlsplit(value)
        # Marketplace tags and Prisma flags are not libpq connection options.
        query=[(k,v) for k,v in parse_qsl(parts.query,keep_blank_values=True) if k not in ('supa','pgbouncer')]
        return urlunsplit(parts._replace(query=urlencode(query)))
    return value


class Database:
    def __init__(self, url=None, sqlite_path=None):
        self.url = url or (os.environ.get('PULSE_DATABASE_URL') or os.environ.get('SUPABASE_POSTGRES_URL') or os.environ.get('DATABASE_URL') or os.environ.get('POSTGRES_URL') if not sqlite_path else None)
        self.url=postgres_url(self.url)
        self.path = sqlite_path
        if not self.url and not self.path:
            raise RuntimeError('Connect a PostgreSQL database in Vercel Storage and set DATABASE_URL')
        self.ensure_schema(SCHEMA)

    def ensure_schema(self,statements):
        identity=(self.url or str(self.path),tuple(statements))
        with _schema_lock:
            if self.url and identity in _schema_ready:return
            with self.transaction() as db:
                for statement in statements:db.execute(statement)
                if self.url and '.supabase.' in self.url:
                    # Only the server's Postgres role may access Pulse's private tables.
                    for statement in statements:
                        table=statement.split('EXISTS ',1)[1].split(' ',1)[0]
                        db.execute('ALTER TABLE '+table+' ENABLE ROW LEVEL SECURITY')
                        db.execute('REVOKE ALL ON TABLE '+table+' FROM anon, authenticated')
            if self.url:_schema_ready.add(identity)

    @contextmanager
    def transaction(self):
        if self.url:
            import psycopg
            from psycopg.rows import dict_row
            connection = psycopg.connect(self.url, row_factory=dict_row, connect_timeout=10, sslmode='require',prepare_threshold=None)
        else:
            connection = sqlite3.connect(str(self.path), timeout=15)
            connection.row_factory = sqlite3.Row
            connection.execute('BEGIN IMMEDIATE')
        class Query:
            def execute(_, statement, params=()):
                statement=statement.replace('?', '%s') if self.url else statement
                # With no bound parameters, libpq must receive the literal SQL.
                # An empty parameter tuple still parses '%' in LIKE patterns.
                return connection.execute(statement,params) if params else connection.execute(statement)
        try:
            yield Query()
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def cache(self, key):
        with self.transaction() as db:
            row = db.execute('SELECT value,updated FROM pulse_cache WHERE key=?', (key,)).fetchone()
            return {'data':json.loads(row['value']), 'at':row['updated']} if row else None

    def put(self, key, value):
        with self.transaction() as db:
            db.execute('INSERT INTO pulse_cache(key,value,updated) VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated=excluded.updated',
                       (key, json.dumps(value, allow_nan=False), int(time.time())))

    def enqueue(self, kind, body, actor, ident, duration=1800):
        now = int(time.time())
        with self.transaction() as db:
            old = db.execute('SELECT * FROM pulse_jobs WHERE id=?', (ident,)).fetchone()
            if old:
                if old['actor'] != actor or old['kind'] != kind or json.loads(old['body']) != body:
                    raise ValueError('Request identifier already belongs to a different action')
                return dict(old)
            db.execute('INSERT INTO pulse_jobs(id,kind,body,state,result,actor,created,expires,claimed) VALUES(?,?,?,?,?,?,?,?,?)',
                       (ident, kind, json.dumps(body), 'queued', None, actor, now, now+duration, None))
            return {'id':ident, 'state':'queued', 'created':now, 'expires':now+duration}

    def claim(self):
        # A claimed mutation is never replayed, including after worker failure.
        now = int(time.time())
        with self.transaction() as db:
            db.execute("UPDATE pulse_jobs SET state='expired' WHERE state='queued' AND expires<?", (now,))
            row = db.execute("SELECT * FROM pulse_jobs WHERE state='queued' ORDER BY created,id LIMIT 1").fetchone()
            if not row:
                return None
            changed = db.execute("UPDATE pulse_jobs SET state='claimed',claimed=? WHERE id=? AND state='queued'", (now,row['id'])).rowcount
            if not changed:
                return None
            return {**dict(row), 'body':json.loads(row['body']), 'state':'claimed'}

    def finish(self, ident, result, state='done'):
        if state not in ('done','error'):
            raise ValueError('Invalid acknowledgement')
        with self.transaction() as db:
            db.execute("UPDATE pulse_jobs SET result=?,state=? WHERE id=? AND state='claimed'", (json.dumps(result,allow_nan=False),state,ident))

    def job(self, ident):
        with self.transaction() as db:
            row = db.execute('SELECT * FROM pulse_jobs WHERE id=?',(ident,)).fetchone()
            if not row:
                return None
            result=dict(row);result['result']=json.loads(result['result']) if result['result'] else None
            if result['kind']=='call-number' and result['state']=='done' and int(time.time())>result['expires']:
                result['result']={'number':None,'message':'Number lookup expired; open the call again'}
                db.execute('UPDATE pulse_jobs SET result=NULL WHERE id=?',(ident,))
            return result

    def purge(self):
        with self.transaction() as db:
            db.execute('DELETE FROM pulse_sessions WHERE expires<?',(int(time.time()),))
            db.execute("UPDATE pulse_jobs SET result=NULL WHERE kind='call-number' AND expires<?",(int(time.time()),))
            db.execute('DELETE FROM pulse_jobs WHERE created<? AND state!=?',(int(time.time())-7*86400,'claimed'))

    def active_jobs(self, window=330):
        """Operations claimed in the last few minutes (Vercel functions stop at 300 s)."""
        now=int(time.time())
        with self.transaction() as db:
            rows=db.execute("SELECT id,kind,body,actor,created,claimed FROM pulse_jobs WHERE state='claimed' AND kind!='read' AND kind!='call-number' AND claimed>=? ORDER BY claimed DESC LIMIT 10",(now-window,)).fetchall()
            values=[]
            for r in rows:
                body=json.loads(r['body'] or '{}');row={'id':r['id'],'kind':r['kind'],'actor':r['actor'],'started':r['claimed'] or r['created'],'elapsed':now-(r['claimed'] or r['created'])}
                row.update({k:body[k] for k in ('provider','action','date','to','report') if k in body})
                progress=db.execute('SELECT value FROM pulse_cache WHERE key=?',('op-progress:'+r['id'],)).fetchone()
                cancel=db.execute('SELECT 1 FROM pulse_cache WHERE key=?',('op-cancel:'+r['id'],)).fetchone()
                row['progress']=json.loads(progress['value']) if progress else None;row['cancelling']=bool(cancel)
                values.append(row)
            return values

    def jobs(self):
        with self.transaction() as db:
            rows=db.execute("SELECT id,kind,state,body,result,created,expires,claimed FROM pulse_jobs WHERE kind!='read' AND kind!='call-number' ORDER BY created DESC LIMIT 30").fetchall()
            values=[]
            for r in rows:
                row=dict(r);body=json.loads(row.pop('body'));result=json.loads(row.pop('result') or '{}')
                row.update(needs_review=r['state']=='claimed' and int(time.time())-(r['claimed'] or r['created'])>120)
                if r['kind']=='/api/connections':
                    row.update({k:body[k] for k in ('provider','action','date','to','report') if k in body})
                    row.update(outcome=result.get('state'),message=result.get('message') or result.get('error'))
                values.append(row)
            return values
