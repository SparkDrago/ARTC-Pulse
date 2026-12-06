"""Versioned reporting identities and immutable, request-local reporting scopes."""
import copy
import hashlib
import json
import re
from functools import wraps
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timedelta
from pathlib import Path
from types import MappingProxyType
from source_clients import DUBAI
from state_io import write

RULES=json.loads((Path(__file__).resolve().parent/'qualifier-rules.json').read_text(encoding='utf-8'))
GROUPS=('qualifiers','outbound')
# Everything below is derived from the seed data file; no names live in code.
SEED=[dict(r) for r in RULES.get('seed_roster',[])]
SEED_BY_NAME={r['name']:r for r in SEED}
QUALIFIERS=[r['name'] for r in SEED if r['group']=='qualifiers']
OUTBOUND=[r['name'] for r in SEED if r['group']=='outbound']
DEFAULT_ALIASES={alias:r['name'] for r in SEED for alias in r.get('aliases',[])}
DEFAULT_LOGINS={login:r['name'] for r in SEED if r['group']=='qualifiers' for login in r.get('calls',[])}
# Last working day per retired identity (data, not code). History is never deleted.
RETIRED=dict(RULES.get('retired_agents',{}))
ACTIVE_QUALIFIERS=[n for n in QUALIFIERS if n not in RETIRED]
_scope=ContextVar('pulse_reporting_roster',default=None)

def stable_id(name):return hashlib.sha256(('pulse-person:'+name.casefold()).encode()).hexdigest()[:20]

def defaults():
    rows=[]
    for seed in SEED:
        name=seed['name'];group=seed['group'];aliases=list(seed.get('aliases',[]))
        rows.append({'id':stable_id(name),'name':name,'group':group,'active':True,'from':seed.get('from','2020-01-01'),'through':None,
            'zoho_user_id':RULES.get('owner_ids',{}).get(name) if group=='qualifiers' else None,
            'calls':list(seed.get('calls',[])),'aux':[name]+aliases,'chat':[name]+aliases,'hr':[name]+aliases})
    return retire({'version':1,'agents':rows,'history':[]})

def retire(value):
    """Archive each retired identity once. A later supervisor Restore is respected."""
    done=value.setdefault('migrations',[])
    for name,through in RETIRED.items():
        marker='retire:'+name+'@'+through
        if marker in done:continue
        for row in value['agents']:
            if row['name']==name and row.get('active',True):
                row['active']=False;row['through']=row.get('through') or through
                value.setdefault('history',[]).append({'at':through+'T23:59:59+04:00','actor':'registry-data','id':row['id'],'action':'archive'})
        done.append(marker)
    return value

def load(root):
    path=Path(root)/'rosters/agents.json'
    value=retire(json.loads(path.read_text(encoding='utf-8'))) if path.exists() else defaults()
    default_ids=RULES.get('owner_ids',{})
    # Confirmed provider spelling belongs to the existing reporting identity,
    # including rosters saved before the source alias was supplied.
    claimed={v.casefold():r['id'] for r in value['agents'] for k in ('aux','chat','hr') for v in r.get(k,[])+[r['name']]}
    held={r.get('zoho_user_id') for r in value['agents'] if r.get('group')=='qualifiers' and r.get('zoho_user_id')}
    for row in value['agents']:
        if row.get('group')!='qualifiers':row['zoho_user_id']=None
        elif not row.get('zoho_user_id') and not row.get('zoho_cleared'):
            # Seed IDs fill only never-set identities; a cleared or reassigned ID is never put back.
            seed_id=default_ids.get(row['name'])
            if seed_id and seed_id not in held:row['zoho_user_id']=seed_id;held.add(seed_id)
        # Confirmed provider spellings from the seed belong to the existing identity,
        # including registries saved before the alias was supplied (never stolen).
        seed=SEED_BY_NAME.get(row['name'])
        if seed and seed['group']==row.get('group'):
            for alias in seed.get('aliases',[]):
                if claimed.get(alias.casefold(),row['id'])!=row['id']:continue
                for channel in ('aux','chat','hr'):
                    if alias not in row.setdefault(channel,[]):row[channel].append(alias)
    return dedupe_zoho_ids(value)

def dedupe_zoho_ids(value):
    """One Zoho user per identity. The active (or most recently assigned) holder keeps it."""
    holders={}
    for row in value['agents']:
        if row.get('group')=='qualifiers' and row.get('zoho_user_id'):holders.setdefault(row['zoho_user_id'],[]).append(row)
    for rows in holders.values():
        if len(rows)<2:continue
        keep=max(rows,key=lambda r:(bool(r.get('active',True)),r.get('zoho_assigned_at') or ''))
        for row in rows:
            if row is not keep:row['zoho_user_id']=None;row['zoho_cleared']=True
    return value

def qualifier_rows(root,include_archived=True):
    return [r for r in load(root)['agents'] if r['group']=='qualifiers' and (include_archived or r.get('active',True))]

def qualifier_names(root,include_archived=True):
    return [r['name'] for r in qualifier_rows(root,include_archived) if r.get('zoho_user_id')]

def revision(value):return hashlib.sha256(json.dumps(value['agents'],sort_keys=True).encode()).hexdigest()[:20]
def today():return datetime.now(DUBAI).date().isoformat()

def members(root,group=None,start=None,end=None,include_archived=False):
    start=start or today();end=end or start
    return [r for r in load(root)['agents'] if (group is None or r['group']==group) and
        (include_archived or r['from']<=end and (not r.get('through') or r['through']>=start))]

def active_members(root,group=None,day=None):
    day=day or today()
    return [r for r in members(root,group,day,day) if r.get('active',True)]

@contextmanager
def scope(root,group='qualifiers',start=None,end=None,active_only=False):
    if group not in (*GROUPS,'all'):raise ValueError('Choose qualifier or outbound reporting')
    start=start or today();end=end or start
    rows=members(root,None if group=='all' else group,start,end)
    if active_only:rows=[r for r in rows if r.get('active',True) and r['name'] in {a['name'] for a in active_members(root,None if group=='all' else group)}]
    token=_scope.set({'root':Path(root),'group':group,'rows':tuple(copy.deepcopy(rows)),'from':start,'to':end})
    try:yield _scope.get()
    finally:_scope.reset(token)

def current():return _scope.get()

def reporting(function):
    @wraps(function)
    def wrapped(root,start,*args,**kwargs):
        if current() is not None:return function(root,start,*args,**kwargs)
        end=args[0] if function.__name__=='report' and args else start
        with scope(root,'qualifiers',start,end):return function(root,start,*args,**kwargs)
    return wrapped
def group():return (current() or {}).get('group','qualifiers')
def rows(day=None):
    source=(current() or {}).get('rows')
    source=source if source is not None else [r for r in defaults()['agents'] if r['group']=='qualifiers']
    return [r for r in source if day is None or r['from']<=day and (not r.get('through') or r['through']>=day)]
def names(day=None):return [r['name'] for r in rows(day)]
def name_key(value):
    """Source names compare case- and spacing-insensitively ('JUMANA  Mutasim ' == 'Jumana Mutasim')."""
    return ' '.join(str(value).split()).casefold()
class AliasMap(dict):
    def get(self,key,default=None):return super().get(name_key(key),default)

def aliases(channel=None,day=None):
    result={}
    for r in rows(day):
        for value in [r['name']]+[v for k in ([channel] if channel else ['aux','chat','hr']) for v in r.get(k,[])]:
            result[name_key(value)]=r['name']
    return AliasMap(result)
def logins(day=None):return MappingProxyType({v.casefold():r['name'] for r in rows(day) for v in r.get('calls',[])})
def bp_display(r):
    display=SEED_BY_NAME.get(r['name'],{}).get('bp_display')
    return display if display and display in r.get('aux',[]) else r.get('aux',[r['name']])[0]
def bp_agents():return [(v,bp_display(r)) for r in rows() for v in r.get('calls',[])]
def find(root,name):return next((r for r in load(root)['agents'] if r['name']==name),None)

def public(root):
    value=load(root)
    unresolved=[]
    for path in sorted((Path(root)/'source-reports').glob('*/roster-coverage.json'),reverse=True)[:7]:
        coverage=json.loads(path.read_text(encoding='utf-8'))
        for channel,names in coverage.get('unmatched',{}).items():
            if names:unresolved.append({'date':path.parent.name,'channel':channel,'names':names})
    return {'agents':value['agents'],'revision':revision(value),'groups':list(GROUPS),
        'unmatched_sources':unresolved,
        'note':'One registry powers Calls, Chats, GreytHR, Zoho and current team views. Outbound agents never enter Zoho Fair Play. Disabling keeps historic records; replacements receive new identities.'}

def save(root,body,actor):
    value=load(root)
    if body.get('revision')!=revision(value):raise ValueError('Roster changed; reload before saving')
    ident=body.get('id');old=next((r for r in value['agents'] if r['id']==ident),None)
    if ident and not old:raise ValueError('Choose an existing roster identity')
    if body.get('action')=='restore':
        if not old:raise ValueError('Choose an archived agent')
        old['active']=True;old['through']=None
    elif body.get('action')=='archive':
        if not old:raise ValueError('Choose an existing agent')
        old['active']=False;old['through']=(datetime.now(DUBAI).date()-timedelta(days=1)).isoformat()
    else:
        name=str(body.get('name','')).strip();cohort=body.get('group')
        if not 3<=len(name)<=80 or not re.fullmatch(r"[\w .’'-]+",name):raise ValueError('Enter an agent name of 3 to 80 characters')
        if cohort not in GROUPS:raise ValueError('Choose qualifier or outbound reporting')
        if old and (old['name']!=name or old['group']!=cohort):raise ValueError('Identity name and team are fixed to preserve history. Archive and add a replacement instead.')
        if not old and any(r['name'].casefold()==name.casefold() for r in value['agents']):raise ValueError('An identity already exists for this name; restore it instead')
        row=copy.deepcopy(old) if old else {'id':stable_id(name),'name':name,'group':cohort,'active':True,'from':today(),'through':None}
        provided='zoho_user_id' in body
        zoho_user_id=body.get('zoho_user_id',old.get('zoho_user_id') if old else None)
        if isinstance(zoho_user_id,str):zoho_user_id=zoho_user_id.strip()
        if cohort=='qualifiers' and zoho_user_id not in (None,'') and (not isinstance(zoho_user_id,str) or not re.fullmatch(r'\d{8,30}',zoho_user_id)):
            raise ValueError('Enter a Zoho user ID containing 8 to 30 digits, or leave it blank until connected')
        if cohort=='outbound':zoho_user_id=None
        holder=next((r for r in value['agents'] if zoho_user_id and r['id']!=(old or {}).get('id') and r.get('zoho_user_id')==zoho_user_id),None)
        if holder and holder.get('active',True):
            raise ValueError('That Zoho user ID belongs to '+holder['name']+'. Clear it on their identity first, or archive them.')
        if holder:
            # A Zoho user reused for a new person: move it off the archived identity, keep their history.
            holder['zoho_user_id']=None;holder['zoho_cleared']=True
            value['history'].append({'at':datetime.now(DUBAI).isoformat(),'actor':actor,'id':holder['id'],'action':'zoho_id_transferred'})
        seed_id=RULES.get('owner_ids',{}).get(name)
        if not old and not provided and cohort=='qualifiers' and name in QUALIFIERS and seed_id and not any(r.get('zoho_user_id')==seed_id for r in value['agents']):
            zoho_user_id=seed_id
        if (zoho_user_id or None)!=row.get('zoho_user_id'):row['zoho_assigned_at']=datetime.now(DUBAI).isoformat()
        row['zoho_user_id']=zoho_user_id or None
        if cohort=='qualifiers' and not row['zoho_user_id'] and provided:row['zoho_cleared']=True
        elif row['zoho_user_id']:row.pop('zoho_cleared',None)
        for field in ('calls','aux','chat','hr'):
            items=body.get(field,[])
            if not isinstance(items,list) or len(items)>12 or any(not isinstance(v,str) or not 1<=len(v.strip())<=100 or any(ord(c)<32 for c in v) for v in items):raise ValueError('Use up to 12 source aliases per field')
            row[field]=list(dict.fromkeys(v.strip().casefold() if field=='calls' else v.strip() for v in items))
            if field!='calls' and name not in row[field]:row[field].insert(0,name)
            for other in value['agents']:
                candidates=other.get('calls',[]) if field=='calls' else [v for k in ('aux','chat','hr') for v in other.get(k,[])]+[other['name']]
                if other['id']!=row['id'] and {v.casefold() for v in row[field]} & {v.casefold() for v in candidates}:
                    raise ValueError('A source alias already belongs to another identity, including archived history')
        if old:value['agents'][value['agents'].index(old)]=row
        else:value['agents'].append(row)
    value['history'].append({'at':datetime.now(DUBAI).isoformat(),'actor':actor,'id':ident or stable_id(name),'action':body.get('action','save')})
    write(Path(root)/'rosters/agents.json',value)
    return {'saved':True,**public(root)}

def source_supported(root,day,name,channel):
    record=find(root,name)
    if not record:return name in QUALIFIERS
    path=Path(root)/'source-reports'/day/'roster-coverage.json'
    manifest=json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    if channel not in manifest:return name in QUALIFIERS
    return record['id'] in manifest[channel]

def record_coverage(root,day,channels,seen=None,unmatched=None):
    path=Path(root)/'source-reports'/day/'roster-coverage.json'
    value=json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    ids=[r['id'] for r in rows(day) if not unmatched or seen is None or r['name'] in seen]
    for channel in channels:value[channel]=ids
    for channel in channels:value.setdefault('unmatched',{})[channel]=sorted(unmatched or [])[:30]
    write(path,value)
