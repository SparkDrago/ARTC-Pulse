"""Encrypted durable artifacts and fenced operations; temporary files are disposable."""
import base64
import hashlib
import json
import os
import re
import secrets
import tempfile
import shutil
import time
import zlib
import threading
from collections import OrderedDict
from contextlib import contextmanager
from pathlib import Path
from cryptography.fernet import Fernet
from state_io import checkpoint

SCHEMA = [
    'CREATE TABLE IF NOT EXISTS pulse_artifacts (path TEXT PRIMARY KEY, value TEXT NOT NULL, updated BIGINT NOT NULL)',
    'CREATE TABLE IF NOT EXISTS pulse_secrets (name TEXT PRIMARY KEY, value TEXT NOT NULL)',
    'CREATE TABLE IF NOT EXISTS pulse_leases (name TEXT PRIMARY KEY, token TEXT NOT NULL, expires BIGINT NOT NULL)',
]
_artifact_cache=OrderedDict()
_artifact_lock=threading.RLock()
_CACHE_BYTES=24_000_000

def artifact_bytes(value):
    item=unseal(value);raw=base64.b64decode(item['bytes'])
    if item.get('codec')=='zlib':
        decoder=zlib.decompressobj();raw=decoder.decompress(raw,50_000_001)
        if len(raw)>50_000_000 or not decoder.eof:raise ValueError('Cloud artifact exceeds its size limit')
    return raw


def cipher():
    key = os.environ.get('PULSE_DATA_KEY', '')
    if len(key) < 32:
        raise ValueError('Cloud encryption is not configured')
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(key.encode()).digest()))


def seal(value):
    return cipher().encrypt(json.dumps(value, allow_nan=False).encode()).decode()


def unseal(value):
    return json.loads(cipher().decrypt(value.encode()))


def allowed(path):
    if path in ('rosters/agents.json','podium/career.json','operations/policy.json'):return True
    if re.fullmatch(r'source-reports/\d{4}-\d{2}-\d{2}/roster-coverage\.json',path):return True
    return bool(re.fullmatch(r'(?:fair-play/(?:[a-z-]+/)?[a-zA-Z0-9_.-]+\.json|schedules/(?:\d{4}-\d{2}|supervisor|activity-reviews)\.json|crm/(?:current|actions)\.json|crm/correlation\.key|podium/identity\.key|quality/call-audits\.json|source-reports/\d{4}-\d{2}-\d{2}/(?:brightpattern-(?:aux|surveys|login_logout)\.csv|twixor-(?:closed|missed)\.xlsx|twixor-summary\.json))', path))


@contextmanager
def temporary_workspace(prefix='pulse-'):
    # Python 3.14's tempfile ACL can be unreadable in managed Windows runtimes.
    # Inherit the user's private temporary-folder ACL there; use 0700 on Linux.
    base=Path(os.environ.get('PULSE_TEMP_ROOT',tempfile.gettempdir())).resolve()
    path=base/(prefix+secrets.token_hex(16))
    path.mkdir(mode=0o777 if os.name=='nt' else 0o700)
    try:yield str(path)
    finally:
        resolved=path.resolve()
        if resolved.parent!=base or resolved==base:raise ValueError('Unsafe temporary workspace cleanup')
        shutil.rmtree(resolved)


class Runtime:
    def __init__(self, db):
        self.db = db
        db.ensure_schema(SCHEMA)

    def secret(self, name, value=...):
        with self.db.transaction() as q:
            if value is ...:
                row = q.execute('SELECT value FROM pulse_secrets WHERE name=?', (name,)).fetchone()
                return unseal(row['value']) if row else {}
            if value is None:
                q.execute('DELETE FROM pulse_secrets WHERE name=?', (name,))
            else:
                q.execute('INSERT INTO pulse_secrets VALUES(?,?) ON CONFLICT(name) DO UPDATE SET value=excluded.value', (name, seal(value)))

    def put(self, name, raw, exclusive=False, fence=None):
        if not allowed(name) or len(raw) > 50_000_000:
            raise ValueError('Artifact is outside the cloud data allowlist')
        encrypted = seal({'bytes': base64.b64encode(zlib.compress(raw)).decode(),'codec':'zlib'})
        with self.db.transaction() as q:
            if fence:
                lease = q.execute('SELECT token,expires FROM pulse_leases WHERE name=?', ('operations',)).fetchone()
                if not lease or lease['token'] != fence or lease['expires'] <= int(time.time()):
                    raise ValueError('Operation lease expired; stop and inspect the audit')
            if exclusive:
                changed = q.execute('INSERT INTO pulse_artifacts VALUES(?,?,?) ON CONFLICT(path) DO NOTHING', (name, encrypted, int(time.time()))).rowcount
                if not changed:
                    raise ValueError('Allocation already claimed; do not replay writes')
            else:
                q.execute('INSERT INTO pulse_artifacts VALUES(?,?,?) ON CONFLICT(path) DO UPDATE SET value=excluded.value,updated=excluded.updated', (name, encrypted, int(time.time())))

    def put_batch(self,items,fence):
        """Commit a validated report set together; never expose half a chat range."""
        values=[];names=set();now=int(time.time())
        for name,raw in items:
            if not allowed(name) or len(raw)>50_000_000 or name in names:raise ValueError('Invalid report batch artifact')
            names.add(name);values.append((name,seal({'bytes':base64.b64encode(zlib.compress(raw)).decode(),'codec':'zlib'}),now))
        with self.db.transaction() as q:
            lease=q.execute('SELECT token,expires FROM pulse_leases WHERE name=?',('operations',)).fetchone()
            if not fence or not lease or lease['token']!=fence or lease['expires']<=int(time.time()):raise ValueError('Operation lease expired; previous reports were kept')
            for row in values:q.execute('INSERT INTO pulse_artifacts VALUES(?,?,?) ON CONFLICT(path) DO UPDATE SET value=excluded.value,updated=excluded.updated',row)

    @contextmanager
    def workspace(self, mutate=False, files=None, report_range=None, source_names=None):
        if mutate and (files is not None or report_range is not None or source_names is not None):raise ValueError('Mutations require complete durable state')
        fence = secrets.token_hex(24)
        if mutate:
            now = int(time.time())
            with self.db.transaction() as q:
                changed = q.execute('INSERT INTO pulse_leases VALUES(?,?,?) ON CONFLICT(name) DO UPDATE SET token=excluded.token,expires=excluded.expires WHERE pulse_leases.expires<=?', ('operations', fence, now+280, now)).rowcount
                if not changed:
                    raise ValueError('Another cloud operation is running; wait for its result')
        try:
            with temporary_workspace() as folder:
                root = Path(folder)
                with self.db.transaction() as q:
                    # Metadata is small. Fetch only selected, changed encrypted artifacts.
                    if files is not None:
                        files=sorted(files)
                        meta=q.execute('SELECT path,updated'+(',md5(value) AS fingerprint' if self.db.url else '')+' FROM pulse_artifacts WHERE path IN ('+','.join('?' for _ in files)+')',tuple(files)).fetchall() if files else []
                    else:meta=q.execute('SELECT path,updated'+(',md5(value) AS fingerprint' if self.db.url else '')+' FROM pulse_artifacts').fetchall()
                    if report_range:
                        start,end=report_range
                        meta=[r for r in meta if not r['path'].startswith('source-reports/') or start<=r['path'].split('/')[1]<=end]
                    if source_names is not None:meta=[r for r in meta if not r['path'].startswith('source-reports/') or r['path'].rsplit('/',1)[1] in source_names]
                    rows=[];missing=[]
                    with _artifact_lock:
                        for row in meta:
                            ident=(self.db.url,row['path'],row['fingerprint']) if self.db.url and not mutate else None
                            cached=_artifact_cache.get(ident) if ident else None
                            if cached is None:missing.append((row,ident))
                            else:rows.append({'path':row['path'],'value':cached});_artifact_cache.move_to_end(ident)
                    if missing:
                        fetched=q.execute('SELECT path,value FROM pulse_artifacts WHERE path IN ('+','.join('?' for _ in missing)+')',tuple(row['path'] for row,_ in missing)).fetchall()
                        identities={row['path']:ident for row,ident in missing}
                        for row in fetched:
                            rows.append(row);ident=identities[row['path']]
                            if ident and len(row['value'])<=_CACHE_BYTES:
                                with _artifact_lock:
                                    _artifact_cache[ident]=row['value']
                                    while sum(len(v) for v in _artifact_cache.values())>_CACHE_BYTES:_artifact_cache.popitem(last=False)
                for row in rows:
                    if not allowed(row['path']):
                        raise ValueError('Cloud artifact path failed validation')
                    path = root/row['path']; path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(artifact_bytes(row['value']))
                def persist(path, raw, exclusive=False):
                    if not mutate:
                        raise ValueError('Read-only cloud view attempted a state change')
                    self.put(path.resolve().relative_to(root.resolve()).as_posix(), raw, exclusive, fence)
                def persist_batch(items):
                    if not mutate:raise ValueError('Read-only cloud view attempted a state change')
                    self.put_batch([(path.resolve().relative_to(root.resolve()).as_posix(),raw) for path,raw in items],fence)
                persist.batch=persist_batch
                token = checkpoint.set(persist)
                try:
                    yield root, persist
                finally:
                    checkpoint.reset(token)
        finally:
            if mutate:
                with self.db.transaction() as q:
                    q.execute('DELETE FROM pulse_leases WHERE name=? AND token=?', ('operations', fence))
