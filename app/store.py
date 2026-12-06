"""Allowlisted canonical CSV importer and a local SQLite event store."""
import csv
import hashlib
import io
import json
import math
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from engine import instant, ROLES

SCHEMAS = {
 'agents':['record_id','name','team','updated_at'],
 'intervals':['record_id','agent_id','role','start_at','end_at','activity','share','adherent','updated_at'],
 'work':['record_id','source','unit_id','agent_id','role','completed_at','credit_share','valid','updated_at'],
 'qa':['record_id','agent_id','role','work_at','reviewed_at','earned','possible','critical_failure','updated_at'],
 'outcomes':['record_id','agent_id','role','cohort_at','matures_at','success','target_probability','updated_at'],
 'sla':['record_id','agent_id','role','due_at','responded_at','target_probability','updated_at'],
 'status':['record_id','agent_id','observed_at','logged','acd_state','reason','duration_seconds','updated_at'],
}
BOOLS={'adherent','valid','critical_failure','success','logged'}
NUMBERS={'share','credit_share','earned','possible','target_probability','duration_seconds'}
NULLABLE={'responded_at','success'}


def parse_csv(table, text):
    if table not in SCHEMAS:
        raise ValueError('Unknown import type')
    reader=csv.DictReader(io.StringIO(text.lstrip('\ufeff')))
    if reader.fieldnames is None or set(reader.fieldnames)!=set(SCHEMAS[table]) or len(reader.fieldnames)!=len(SCHEMAS[table]):
        raise ValueError('Headers must match the template: '+', '.join(SCHEMAS[table]))
    rows=[]
    seen=set()
    for n,r in enumerate(reader,2):
        try:
            if None in r or any(v is None for v in r.values()):
                raise ValueError('Wrong number of columns')
            if len(rows)>=20000:
                raise ValueError('Limit is 20,000 rows per file')
            r={k:v.strip() for k,v in r.items()}
            for k,v in list(r.items()):
                if len(v)>250:
                    raise ValueError(k+' is too long')
                if not v and k in NULLABLE:
                    r[k]=None
                elif k in BOOLS:
                    if v.lower() not in ('true','false','1','0'):
                        raise ValueError(k+' must be true or false')
                    r[k]=v.lower() in ('true','1')
                elif k in NUMBERS:
                    r[k]=float(v)
                    if not math.isfinite(r[k]) or r[k]<0:
                        raise ValueError(k+' must be finite and nonnegative')
                elif k.endswith('_at'):
                    instant(v)
                elif not v and k not in ('reason','acd_state'):
                    raise ValueError(k+' is required')
            if r['record_id'] in seen:
                raise ValueError('Duplicate record_id in file')
            seen.add(r['record_id'])
            if 'role' in r and r['role'] not in ROLES:
                raise ValueError('role must be voice, chat or crm')
            for k in ('share','credit_share','target_probability'):
                if k in r and not 0<r[k]<=1:
                    raise ValueError(k+' must be greater than 0 and at most 1')
            if table=='intervals':
                if instant(r['end_at'])<=instant(r['start_at']):
                    raise ValueError('end_at must follow start_at')
                if r['activity'] not in ('work','break','coaching','outage','unknown'):
                    raise ValueError('Unknown activity')
            if table=='qa' and (r['possible']<=0 or r['earned']>r['possible'] or instant(r['reviewed_at'])<instant(r['work_at'])):
                raise ValueError('Invalid audit points or review time')
            if table=='outcomes' and instant(r['matures_at'])<=instant(r['cohort_at']):
                raise ValueError('matures_at must follow cohort_at')
            rows.append(r)
        except ValueError as e:
            raise ValueError(f'Row {n}: {e}') from None
    if not rows:
        raise ValueError('The file contains no data rows')
    return rows


def validate_all(data):
    agents={r['record_id'] for r in data['agents']}
    for table,rows in data.items():
        for r in rows:
            if 'agent_id' in r and r['agent_id'] not in agents:
                raise ValueError(f"Unknown agent {r['agent_id']}; import the agents template first")
    # Canonical intervals are already normalized schedule slices. Concurrent shares
    # are accepted only for exactly matching bounds, with total allocation <=1.
    groups={}
    for r in data['intervals']:
        groups.setdefault(r['agent_id'],[]).append(r)
    for agent,rows in groups.items():
        endpoints=sorted(set(instant(r[k]) for r in rows for k in ('start_at','end_at')))
        events={}
        for r in rows:
            events.setdefault(instant(r['start_at']),[]).append((1,r))
            events.setdefault(instant(r['end_at']),[]).append((-1,r))
        active={}
        for t in endpoints:
            for kind,r in sorted(events[t],key=lambda x:x[0]):
                if kind<0: active.pop(r['record_id'],None)
                else: active[r['record_id']]=r
            if active:
                current=list(active.values())
                if len({(instant(r['start_at']),instant(r['end_at']),r['activity']) for r in current})!=1 or abs(sum(r['share'] for r in current)-1)>1e-8:
                    raise ValueError(f'Agent {agent}: intervals must be disjoint or identical slices whose shares sum to 1; import all simultaneous shares together')
    credits={}
    for r in data['work']:
        if r['valid']:
            credits[r['unit_id']]=credits.get(r['unit_id'],0)+r['credit_share']
    if any(v>1+1e-8 for v in credits.values()):
        raise ValueError('Canonical unit credit exceeds 1; check duplicates or transfer shares across sources')


class Store:
    def __init__(self,path):
        self.path=Path(path)
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.connect() as c:
            c.executescript('''
              PRAGMA journal_mode=WAL;
              CREATE TABLE IF NOT EXISTS records(dataset TEXT,kind TEXT,record_id TEXT,payload TEXT,PRIMARY KEY(dataset,kind,record_id));
              CREATE TABLE IF NOT EXISTS batches(id INTEGER PRIMARY KEY,dataset TEXT,kind TEXT,digest TEXT,rows INTEGER,created_at TEXT,UNIQUE(dataset,kind,digest));
              CREATE TABLE IF NOT EXISTS revisions(id INTEGER PRIMARY KEY,dataset TEXT,kind TEXT,record_id TEXT,old_payload TEXT,new_payload TEXT,created_at TEXT);
            ''')

    @contextmanager
    def connect(self):
        c=sqlite3.connect(self.path,timeout=30)
        c.row_factory=sqlite3.Row
        try:
            with c:
                yield c
        finally:
            c.close()

    def load(self,dataset,c=None):
        if dataset not in ('demo','reports'):
            raise ValueError('Unknown dataset')
        if c is None:
            with self.connect() as conn:
                return self.load(dataset,conn)
        result={k:[] for k in SCHEMAS}
        for r in c.execute('SELECT kind,payload FROM records WHERE dataset=? ORDER BY record_id',(dataset,)):
            result[r['kind']].append(json.loads(r['payload']))
        return result

    def ingest(self,table,text,commit=False,dataset='reports'):
        rows=parse_csv(table,text)
        digest=hashlib.sha256(text.encode()).hexdigest()
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            existing=self.load(dataset,c)
            if c.execute('SELECT id FROM batches WHERE dataset=? AND kind=? AND digest=?',(dataset,table,digest)).fetchone():
                return {'duplicate':True,'rows':len(rows),'written':0,'message':'This file was already imported'}
            old={r['record_id']:r for r in existing[table]}
            merged=dict(old)
            skipped=0
            for r in rows:
                previous=old.get(r['record_id'])
                if previous:
                    delta=(instant(r['updated_at'])-instant(previous['updated_at'])).total_seconds()
                    if delta<0:
                        skipped+=1
                        continue
                    if delta==0 and r!=previous:
                        raise ValueError('Conflicting record at the same updated_at: '+r['record_id'])
                merged[r['record_id']]=r
            existing[table]=list(merged.values())
            validate_all(existing)
            changed=[r for key,r in merged.items() if old.get(key)!=r]
            if commit:
                now=datetime.now(timezone.utc).isoformat()
                for r in changed:
                    payload=json.dumps(r,sort_keys=True)
                    if r['record_id'] in old:
                        c.execute('INSERT INTO revisions(dataset,kind,record_id,old_payload,new_payload,created_at) VALUES(?,?,?,?,?,?)',(dataset,table,r['record_id'],json.dumps(old[r['record_id']]),payload,now))
                    c.execute('INSERT OR REPLACE INTO records VALUES(?,?,?,?)',(dataset,table,r['record_id'],payload))
                c.execute('INSERT INTO batches(dataset,kind,digest,rows,created_at) VALUES(?,?,?,?,?)',(dataset,table,digest,len(rows),now))
            return {'duplicate':False,'rows':len(rows),'written':len(changed) if commit else 0,'would_write':len(changed),'older_ignored':skipped,'preview':rows[:5]}

    def history(self):
        with self.connect() as c:
            return [dict(r) for r in c.execute("SELECT kind,rows,created_at FROM batches WHERE dataset='reports' ORDER BY id DESC LIMIT 20")]


def to_csv(table,rows):
    output=io.StringIO(newline='')
    w=csv.DictWriter(output,fieldnames=SCHEMAS[table],lineterminator='\n')
    w.writeheader()
    for r in rows:
        w.writerow({k:'' if r.get(k) is None else r.get(k,'') for k in SCHEMAS[table]})
    return output.getvalue()
