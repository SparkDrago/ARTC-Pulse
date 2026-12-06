"""Fair Play plans and verified claims for the direct manual cloud executor."""
import argparse
import hashlib
import json
import sys
import threading
import re
import uuid
from datetime import datetime, timedelta
from pathlib import Path
import supervisor
from crm import rules, same_cohort
from native_reports import AGENTS
from source_clients import DUBAI

BASE=Path(__file__).resolve().parent
LOCK=threading.RLock()
# Citroën specialist identity comes from the registry data file, not code.
JAFFAR=__import__('rosters').RULES.get('citroen_specialist')
BRAND_POLICY='citroen-only-availability-v2'
FIELDS='id, Owner, Brand, Lead_Status, Created_Date, No_Answer, Modified_Time'


def read(root,name,default):
    p=Path(root)/'fair-play'/name
    return json.loads(p.read_text(encoding='utf-8')) if p.exists() else default


def write(root,name,value):
    from state_io import write as durable_write
    durable_write(Path(root)/'fair-play'/name,value)


def claim(root,name,value):
    from state_io import write as durable_write
    durable_write(Path(root)/'fair-play'/name,value,exclusive=True)


def settings(root):
    value={'enabled':True,'mode':'scheduled','time':'08:00','interval_hours':4,'day_end':'18:00','citroen_primary':None,'citroen_backup':None,'excluded_agents':[],'roster_source':'greythr',
            'timezone':'Asia/Dubai','scope':'pending + overdue','preserve_allocations':True} | read(root,'settings.json',{})
    value['jaffar_include_suzuki']=bool(value.get('jaffar_include_suzuki',False))
    import zoho_config
    value['zoho_filters']=zoho_config.normalize(value.get('zoho_filters')) or zoho_config.defaults()
    value.pop('absent_jaffar',None)
    value['citroen_specialist']=JAFFAR
    value['opt_out_reasons']={k:v for k,v in (value.get('opt_out_reasons') or {}).items() if k in value['excluded_agents']}
    value['eligibility_revision']=hashlib.sha256(json.dumps(sorted(value['excluded_agents'])).encode()).hexdigest()[:20]
    return value


def recipients(root,day=None):
    """Name → Zoho user ID for every identity allowed to receive new leads today."""
    import rosters
    excluded=set(settings(root)['excluded_agents'])
    return {r['name']:r['zoho_user_id'] for r in rosters.active_members(root,'qualifiers',day) if r.get('zoho_user_id') and r['name'] not in excluded}


def configure(root,body):
    if not isinstance(body,dict) or not body or set(body)-{'enabled','mode','time','interval_hours','day_end','citroen_primary','citroen_backup','excluded_agents','eligibility_revision','roster_source','jaffar_include_suzuki','zoho_filters','_zoho_fields','opt_out_reasons'}: raise ValueError('Choose allocation mode, interval, cover agents, eligibility or pause')
    if 'roster_source' in body and body['roster_source'] not in ('greythr','supervisor-export'):raise ValueError('Choose direct GreytHR or a fresh verified roster export')
    if 'excluded_agents' in body:
        excluded=body['excluded_agents']
        roster_names=__import__('rosters').qualifier_names(root) or AGENTS
        if not isinstance(excluded,list) or any(not isinstance(n,str) or n not in roster_names for n in excluded) or len(set(excluded))!=len(excluded):raise ValueError('Choose Fair Play eligibility from the shared qualifier roster')
    elif 'eligibility_revision' in body:raise ValueError('Choose Fair Play eligibility to save')
    if 'opt_out_reasons' in body:
        reasons=body['opt_out_reasons']
        if not isinstance(reasons,dict) or len(reasons)>50 or any(not isinstance(k,str) or not isinstance(v,str) or len(v.strip())>60 or any(ord(c)<32 for c in v) for k,v in reasons.items()):
            raise ValueError('Use a short reason (up to 60 characters) for each opted-out agent')
        body['opt_out_reasons']={k:v.strip() for k,v in reasons.items() if v.strip()}
    if 'enabled' in body and type(body['enabled']) is not bool: raise ValueError('Choose enabled or paused')
    if 'jaffar_include_suzuki' in body and type(body['jaffar_include_suzuki']) is not bool:raise ValueError('Choose whether the Citroën specialist may also receive Suzuki leads')
    if 'zoho_filters' in body:
        import zoho_config
        schema=body.get('_zoho_fields')
        if not isinstance(schema,list):raise ValueError('Load the current Zoho fields before saving these filters')
        body['zoho_filters']=zoho_config.validate(body['zoho_filters'],schema)
    if 'mode' in body and body['mode'] not in ('scheduled','manual'): raise ValueError('Choose scheduled or manual only')
    if 'time' in body and (not isinstance(body['time'],str) or not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d',body['time'])): raise ValueError('Choose a valid Dubai allocation time')
    if 'day_end' in body and (not isinstance(body['day_end'],str) or not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d',body['day_end'])): raise ValueError('Choose a valid Dubai end time')
    if 'interval_hours' in body and (type(body['interval_hours']) is not int or body['interval_hours'] not in (3,4)): raise ValueError('Choose a three or four hour interval')
    for key in ('citroen_primary','citroen_backup'):
        if key in body and body[key] is not None and body[key] not in [n for n in (__import__('rosters').qualifier_names(root) or AGENTS) if n!=JAFFAR]: raise ValueError('Choose a cover agent from the qualifier roster')
    with LOCK:
        saved=settings(root)
        if 'excluded_agents' in body and body.get('eligibility_revision')!=saved['eligibility_revision']:raise ValueError('Fair Play eligibility changed; refresh before saving')
        saved.update({k:v for k,v in body.items() if k not in ('eligibility_revision','_zoho_fields')});saved.pop('eligibility_revision',None)
        # Reasons only describe people who are currently opted out.
        saved['opt_out_reasons']={k:v for k,v in (saved.get('opt_out_reasons') or {}).items() if k in saved['excluded_agents']}
        if saved['day_end']<=saved['time']: raise ValueError('Allocation end time must be after its start time')
        if saved['citroen_primary'] and saved['citroen_primary']==saved['citroen_backup']: raise ValueError('Primary and backup cover must be different agents')
        saved.update(updated_at=datetime.now(DUBAI).isoformat());write(root,'settings.json',saved)
    return settings(root)


def request_file(ident):
    if not isinstance(ident,str) or not re.fullmatch(r'[0-9a-f]{32}',ident): raise ValueError('Invalid allocation request')
    return 'requests/'+ident+'.json'


def run_file(day,request_id=None,slot=None):
    supervisor.valid_day(day)
    if request_id: request_file(request_id)
    if slot and not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d',slot): raise ValueError('Invalid allocation slot')
    return 'runs/'+day+'-'+request_id+'.json' if request_id else ('scheduled/'+day+'-'+slot.replace(':','')+'.json' if slot else day+'.json')


def requests(root):
    return sorted([json.loads(p.read_text(encoding='utf-8')) for p in (Path(root)/'fair-play'/'requests').glob('*.json')],key=lambda r:r['requested_at'],reverse=True)


def request_now(root,body=None,now=None,external=None):
    now=now or datetime.now(DUBAI)
    if not settings(root)['enabled']: raise ValueError('Fair Play is paused; enable it before distributing')
    with LOCK:
        if external:
            ident=external.get('id','')
            if not isinstance(ident,str) or len(ident)!=32 or any(c not in '0123456789abcdef' for c in ident): raise ValueError('Invalid hosted request identifier')
            original=datetime.fromtimestamp(external['created'],DUBAI)
            expiry=datetime.fromtimestamp(external['expires'],DUBAI)
            if original.date()!=now.date() or original>now+timedelta(seconds=10) or expiry<=now or expiry>original+timedelta(minutes=30): raise ValueError('Hosted manual request expired or has an invalid time window')
            existing_external=read(root,request_file(ident),{})
            if existing_external: return existing_external
        if unresolved_audit(root): raise ValueError('A previous allocation needs owner audit before a new distribution')
        existing=next((r for r in requests(root) if r['state'] in ('queued','running')),None)
        if existing: return existing
        if any(r.get('state')=='running' for r in all_runs(root)): raise ValueError('An allocation is already running')
        ident=external['id'] if external else uuid.uuid4().hex
        job={'id':ident,'date':now.date().isoformat(),'state':'queued','requested_at':(original if external else now).isoformat(),
             'expires_at':(expiry if external else now+timedelta(minutes=30)).isoformat(),'message':'Queued for the connected Zoho worker; normally starts within one minute.'}
        write(root,request_file(ident),job)
    return job


def cancel_request(root,body):
    with LOCK:
        name=request_file(body.get('id'));job=read(root,name,{})
        if job.get('state')!='queued': raise ValueError('Only a queued allocation can be cancelled; pause allocation to stop further running batches')
        job.update(state='cancelled',message='Cancelled by supervisor',finished_at=datetime.now(DUBAI).isoformat());write(root,name,job)
    return job


def all_runs(root):
    paths=list((Path(root)/'fair-play').glob('????-??-??.json'))+list((Path(root)/'fair-play'/'runs').glob('*.json'))+list((Path(root)/'fair-play'/'scheduled').glob('*.json'))
    return sorted([json.loads(p.read_text(encoding='utf-8')) for p in paths],key=lambda r:r.get('started_at',''),reverse=True)


def unresolved_audit(root):
    return next((r for r in all_runs(root) if r.get('requires_audit') or (r.get('state') in ('partial','failed') and 'rows' in r and not r.get('audited_at'))),None)


def schedule_slots(config):
    start=supervisor.minute(config['time']);end=supervisor.minute(config['day_end'])
    return [f'{m//60:02d}:{m%60:02d}' for m in range(start,end,config['interval_hours']*60)]


def active_slot(config,now):
    if not config['enabled'] or config['mode']!='scheduled': return None
    for slot in schedule_slots(config):
        h,m=map(int,slot.split(':'));start=now.replace(hour=h,minute=m,second=0,microsecond=0)
        if start<=now<min(start+timedelta(hours=1),now.replace(hour=int(config['day_end'][:2]),minute=int(config['day_end'][3:]),second=0,microsecond=0)):return slot
    return None


def scheduled_window(config,now):return active_slot(config,now) is not None


def execution_allowed(root,day,now,request_id=None,slot=None):
    if (Path(root)/'hosting'/'cloud-mode.json').exists():return False
    if not settings(root)['enabled'] or now.date().isoformat()!=day: return False
    if not request_id: return active_slot(settings(root),now)==slot if slot else scheduled_window(settings(root),now)
    job=read(root,request_file(request_id),{})
    return job.get('date')==day and job.get('state') in ('queued','running') and now<datetime.fromisoformat(job['expires_at'])


def due(root,now=None):
    """Cheap worker entry point. An idle tick performs no vendor/CRM calls."""
    if (Path(root)/'hosting'/'cloud-mode.json').exists():return {'kind':'none','message':'Fair Play runs manually on the cloud website'}
    now=now or datetime.now(DUBAI);day=now.date().isoformat();config=settings(root)
    running=next((r for r in all_runs(root) if r.get('state')=='running'),None)
    if running:
        if (now-datetime.fromisoformat(running['started_at'])).total_seconds()>900:
            notices=read(root,'worker-notices.json',{})
            if not notices.get(running['id']):
                notices[running['id']]=now.isoformat();write(root,'worker-notices.json',notices)
                return {'kind':'attention','message':'Allocation remains claimed for over 15 minutes; inspect its audit before retrying owner changes'}
        return {'kind':'none','message':'An allocation is already claimed; do not replay writes'}
    blocked=unresolved_audit(root)
    if blocked:
        notices=read(root,'worker-notices.json',{})
        key='audit:'+blocked['id']
        if key not in notices:
            notices[key]=now.isoformat();write(root,'worker-notices.json',notices)
            return {'kind':'attention','message':'Previous allocation needs a fresh owner audit before further distribution; no automatic retry will run'}
        if now.hour==8 and not read(root,'reports/'+day+'.json',{}):return {'kind':'refresh','date':day}
        return {'kind':'none','message':'Owner audit is required; further allocation is blocked'}
    for job in reversed(requests(root)):
        if job['state']!='queued': continue
        if now>=datetime.fromisoformat(job['expires_at']) or job['date']!=day:
            job.update(state='expired',message='Request expired before collection; click Distribute now again',finished_at=now.isoformat())
            write(root,request_file(job['id']),job)
            return {'kind':'attention','message':job['message']}
        if config['enabled']: return {'kind':'manual','date':day,'request_id':job['id']}
    slot=active_slot(config,now)
    if slot and not read(root,run_file(day,slot=slot),{}) and not (slot==config['time'] and read(root,day+'.json',{})):
        return {'kind':'scheduled','date':day,'slot':slot}
    if now.hour==8 and not read(root,'reports/'+day+'.json',{}): return {'kind':'refresh','date':day}
    return {'kind':'none','message':'No allocation or reporting work due'}


def reported(root,day):
    supervisor.valid_day(day);write(root,'reports/'+day+'.json',{'at':datetime.now(DUBAI).isoformat()})
    return {'saved':True}


def fail_collection(root,day,error,request_id=None,slot=None):
    """Record a pre-write collection failure once, rather than retry every tick."""
    supervisor.valid_day(day)
    with LOCK:
        name=run_file(day,request_id,slot)
        if read(root,name,{}): raise ValueError('A claimed allocation must be finished through its existing audit')
        stamp=datetime.now(DUBAI).isoformat()
        if request_id:
            job=read(root,request_file(request_id),{})
            if job.get('state')!='queued': raise ValueError('No queued request to fail')
            job.update(state='failed',message=error,finished_at=stamp);write(root,request_file(request_id),job)
        value={'id':uuid.uuid4().hex,'date':day,'request_id':request_id,'slot':slot,'state':'failed','started_at':stamp,'finished_at':stamp,
               'execution':'manual' if request_id else 'scheduled','message':error,'changes':[],'results':[],'verified':False}
        write(root,name,value)
    return public(value)


def query(after=None, ids=None, root=None, fields=None, filtered=True):
    config=rules(root);r=config['pending']
    if not same_cohort(r,config['overdue']): raise ValueError('Backlog cohorts no longer agree')
    owners=','.join("'"+v+"'" for v in config['owner_ids'].values())
    select_fields=FIELDS
    if root is not None and fields is not None:
        import zoho_config
        filters=zoho_config.settings(root);zoho_config.validate(filters,fields)
        select_fields=', '.join(dict.fromkeys([*FIELDS.split(', '),*zoho_config.fields_needed(filters)]))
        pending=zoho_config.group(zoho_config.clauses(filters,fields,'pending'))
        overdue=zoho_config.group(zoho_config.clauses(filters,fields,'overdue'))
        # Strict pairwise brackets: Zoho COQL rejects three conditions in one bracket.
        clause=zoho_config.group([f"Owner in ({owners})",zoho_config.group([pending,overdue],'or')])
    else:
        status=','.join("'"+v.replace("'","\\'")+"'" for v in r['excluded_status_query_values'])
        clause=f"((Owner in ({owners}) and {r['after_field']} > '{r['after_value']}') and Lead_Status not in ({status}))"
    if ids is not None:
        if not ids or len(ids)>100 or any(not str(v).isdigit() for v in ids): raise ValueError('Invalid batch IDs')
        ident=f"id in ({','.join(str(v) for v in ids)})"
        # filtered=False (audit): read the current owner of every attempted lead, even one
        # that has since left the backlog (status changed, owner changed by a person, etc.).
        clause=f"({ident} and {clause})" if filtered and root is not None and fields is not None else ident
    elif after:
        if not str(after).isdigit(): raise ValueError('Invalid pagination cursor')
        clause=f"({clause} and id > {after})"
    return f'select {select_fields} from Leads where {clause} order by id asc limit 2000'


def context(root,day,now=None,unavailable=()):
    supervisor.valid_day(day);now=now or datetime.now(DUBAI)
    import rosters
    roster_rows=rosters.qualifier_rows(root)
    all_agents=[r['name'] for r in roster_rows if r.get('zoho_user_id')]
    blocked=set(unavailable)
    active={r['name'] for r in rosters.active_members(root,'qualifiers',day) if r.get('zoho_user_id')}-blocked
    # Always resolve the roster against the live registry (never the built-in seed list),
    # so people added in Accounts are recognised in GreytHR rows.
    with rosters.scope(root,'all',day):
        base,collected=supervisor.base_rows(root,day);saved=supervisor.load(root)
        rows={r['name']:r for r in supervisor.effective_rows(root,day,base,saved)}
    config=settings(root);excluded=set(config['excluded_agents'])
    # People switched off in "Who takes leads" receive nothing, so their roster cannot block a run.
    unknown=[n for n in all_agents if n in active and n not in excluded and (n not in rows or (rows[n].get('planned_minutes') is None and not rows[n].get('leave_recorded')) or (rows[n].get('day_type')=='Regular' and not rows[n].get('intervals') and not rows[n].get('leave_recorded')))]
    eligible=[n for n in all_agents if n in active and n not in excluded and n in rows and rows[n].get('intervals') and not rows[n].get('leave_recorded')]
    fresh=False
    if collected:
        stamp=datetime.fromisoformat(collected)
        fresh=stamp.astimezone(DUBAI).date().isoformat()==day and 0 <= (now-stamp).total_seconds() <= 7200
    reasons=[]
    if unknown:
        hints=roster_hints(root,day)
        reasons.append('Unresolved or missing roster: '+', '.join(n+(' (GreytHR has: '+', '.join(hints[n])+' — add the right one as a GreytHR source name in Accounts)' if hints.get(n) else '') for n in unknown)
            +'. Fix the GreytHR name in Accounts, set an availability override, or switch them off in Who takes leads.')
    if not fresh: reasons.append('Refresh GreytHR for this day before allocation')
    if config['roster_source']=='supervisor-export' and not export_ready(root,day,now,exclude=blocked|excluded):reasons.append('Upload and verify a fresh GreytHR roster export for today; exports expire after two hours')
    if not eligible: reasons.append('No scheduled, opted-in qualifiers available')
    if not settings(root)['enabled']: reasons.append('Fair Play is paused')
    fingerprint=hashlib.sha256(json.dumps([day,BRAND_POLICY,rosters.revision(rosters.load(root)),[(n,rows.get(n)) for n in all_agents],supervisor.revision(saved),{k:config[k] for k in ('citroen_primary','citroen_backup','excluded_agents','roster_source','jaffar_include_suzuki','zoho_filters')},sorted(blocked)],sort_keys=True).encode()).hexdigest()
    return {'date':day,'eligible':eligible,'unknown':unknown,'zoho_unavailable':sorted(blocked),'collected_at':collected,'roster_source':config['roster_source'],'ready':not reasons,'reasons':reasons,'fingerprint':fingerprint,
            'agents':[{'name':n,'eligible':n in eligible,'opted_in':n not in excluded,'opt_out_reason':config['opt_out_reasons'].get(n),
                       'availability':'Opted out' if n in excluded else 'Inactive roster' if n not in active else 'Roster unresolved' if n in unknown else 'Available' if n in eligible else 'Off / leave',
                       'override':rows.get(n,{}).get('supervisor_override',{}).get('kind'),'intervals':rows.get(n,{}).get('intervals',[]),'leave':rows.get(n,{}).get('leave_code')} for n in all_agents if n in active]
            +[{'name':n,'eligible':False,'opted_in':n not in excluded,'availability':'Zoho user inactive','override':None,'intervals':[],'leave':None} for n in all_agents if n in blocked]}

def roster_hints(root,day):
    path=Path(root)/'schedules'/(day[:7]+'.json')
    try:return json.loads(path.read_text(encoding='utf-8')).get('name_suggestions') or {}
    except (OSError,ValueError):return {}


def export_ready(root,day,now=None,exclude=()):
    from roster_import import fresh
    path=Path(root)/'schedules'/(day[:7]+'.json')
    return path.exists() and fresh(json.loads(path.read_text(encoding='utf-8')),day,now,required=[r['name'] for r in __import__('rosters').active_members(root,'qualifiers',day) if r.get('zoho_user_id') and r['name'] not in set(exclude)])


def project(payload,allow_external=False,root=None,require_filters=True):
    if not isinstance(payload,dict) or not isinstance(payload.get('data'),list) or payload.get('info',{}).get('more_records') is not False:
        raise ValueError('A complete Zoho data/info response is required')
    by_id={v:k for k,v in rules(root)['owner_ids'].items()};out=[];seen=set()
    for raw in payload['data']:
        ident=raw.get('id');owner=(raw.get('Owner') or {}).get('id')
        if (not isinstance(ident,str) or not ident.isdigit() or ident in seen
                or (owner not in by_id and (not allow_external or not isinstance(owner,str) or not owner.isdigit()))):
            raise ValueError('Duplicate record, invalid ID or owner outside the qualifier team')
        required=('Brand','Lead_Status','Created_Date','No_Answer','Modified_Time')
        if any(k not in raw for k in required):
            raise ValueError('Incomplete allocation fields')
        if root is not None:
            import zoho_config
            filters=zoho_config.settings(root)
            if require_filters and (any(name not in raw for name in zoho_config.fields_needed(filters)) or not zoho_config.matches(filters,raw)):
                raise ValueError('Zoho backlog row does not match the saved central filters')
        seen.add(ident)
        # Never retain customer names, phones, emails, notes or Owner metadata.
        empty=raw['Brand'] is None or (isinstance(raw['Brand'],str) and raw['Brand'].strip() in ('','-None-'))
        attempt=raw['No_Answer']
        pending=attempt is None or attempt=='' or attempt=='-None-'
        if root is not None and require_filters:
            pending=zoho_config.classify(zoho_config.settings(root),raw)=='pending'
        out.append({'id':ident,'owner':by_id.get(owner,'External owner'),'brand':'Suzuki' if empty else raw['Brand'],'brand_source':raw['Brand'],'status':raw['Lead_Status'],'created':raw['Created_Date'],
                    'kind':'pending' if pending else 'overdue','no_answer':raw['No_Answer'],'modified':raw['Modified_Time']})
    return sorted(out,key=lambda r:int(r['id']))


def in_pool(row,root=None):
    if root is not None:
        # Queried rows have already passed the shared, schema-backed criteria.
        return True
    r=rules(root)['pending']
    return isinstance(row['created'],str) and row['created']>r['after_value'] and row['status'] not in r['excluded_status_query_values']


def allocation_locks(root, exclude_run=None):
    """Import historical verified allocations, including the original live run.

    All planned leads in a complete run are protected, not just transferred ones.
    Successful partial-run writes are protected too; other uncertain rows are not.
    """
    locked={}
    for run in reversed(all_runs(root)):
        if run.get('id')==exclude_run: continue
        if run.get('state')=='audited':
            for result in run.get('results',[]):
                if result.get('success'):locked[result['id']]={'owner':result['to'],'run':run['id']}
            for ident,owner in run.get('assignments',{}).items():locked[ident]={'owner':owner,'run':run['id']}
        elif run.get('state')=='complete' and run.get('verified'):
            assigned=run.get('assignments') if 'assignments' in run else {r['id']:r['owner'] for r in run.get('rows',[]) if r['brand'] in ('Suzuki','Citroen')}
            moved={c['id'] for c in run.get('changes',[])}
            for c in run.get('changes',[]):assigned[c['id']]=c['to']
            for ident,owner in assigned.items():
                # Merely observing a human handoff in a later run does not turn
                # it back into a Fair Play-owned allocation.
                if ident in locked and ident not in moved and owner!=locked[ident]['owner']:continue
                locked[ident]={'owner':owner,'run':run['id']}
        else:
            for r in run.get('results',[]):
                if r.get('success'):locked[r['id']]={'owner':r['to'],'run':run['id']}
    return locked


def locks_digest(locked):return hashlib.sha256(json.dumps(locked,sort_keys=True).encode()).hexdigest()


def citroen_handler(eligible,config,counts,agent_order=None):
    if JAFFAR and JAFFAR in eligible:return JAFFAR,'Citroën specialist scheduled'
    for field,label in [('citroen_primary','Primary cover'),('citroen_backup','Backup cover')]:
        if config.get(field) in eligible:return config[field],label
    agent_order=agent_order or AGENTS
    return min(eligible,key=lambda n:(counts.get(n,0),agent_order.index(n) if n in agent_order else len(agent_order))),'Available roster fallback'


def allocate(rows,eligible,day,locked=None,config=None,agents=None,root=None,archived=()):
    agents=agents or AGENTS
    archived=set(archived)-set(eligible)
    if not eligible or not set(eligible)<=set(agents): raise ValueError('No valid available qualifiers')
    if any(not in_pool(r,root) for r in rows): raise ValueError('Zoho returned a lead outside the confirmed backlog')
    locked=locked or {};config=config or {}
    unknown=[r for r in rows if r['brand'] not in ('Suzuki','Citroen')]
    before={n:sum(r['owner']==n for r in rows) for n in agents}
    handler,cover_reason=citroen_handler(eligible,config,before,agents)
    reserved={handler}
    if config.get('jaffar_include_suzuki',False):reserved.discard(JAFFAR)
    elif JAFFAR:reserved.add(JAFFAR)
    suzuki_eligible=[n for n in eligible if n not in reserved]
    # The supervisor explicitly reserved Jaffar and the active cover for Citroen.
    # Existing Suzuki allocations on those owners are the targeted new exception.
    specialization={r['id'] for r in rows if r['brand']=='Suzuki' and r['owner'] in reserved}
    # Release a Fair Play allocation only while its recorded owner still owns
    # it. A later human handoff must not be mistaken for our stale assignment.
    unavailable={r['id'] for r in rows if r['brand']=='Suzuki' and r['id'] in locked
                 and r['owner']==locked[r['id']]['owner'] and r['owner'] not in eligible}
    # Archived people never return, so even human handoffs to them must move;
    # a lead must not sit with an owner who can no longer work it.
    retired={r['id'] for r in rows if r['brand']=='Suzuki' and r['owner'] in archived and r['id'] in locked and r['id'] not in unavailable}
    unavailable|=retired
    released=specialization|unavailable
    suzuki=[r for r in rows if r['brand']=='Suzuki' and (r['id'] not in locked or r['id'] in released)]
    if suzuki and not suzuki_eligible:raise ValueError('No available Suzuki qualifier outside the Citroen role; collect a fresh roster or review availability')
    # Other protected assignments and later human handoffs keep their live owner.
    assignments={r['id']:r['owner'] for r in rows if (r['id'] in locked and r['id'] not in released) or r['brand'] not in ('Suzuki','Citroen')}
    citroen=[r for r in rows if r['brand']=='Citroen'];coverage_changes=0
    for r in citroen:
        if r['id'] in locked and r['owner']!=handler:coverage_changes+=1
        assignments[r['id']]=handler
    counts={n:sum(v==n for v in assignments.values()) for n in suzuki_eligible}
    rotate=datetime.fromisoformat(day).date().toordinal()%len(suzuki_eligible) if suzuki_eligible else 0
    order=suzuki_eligible[rotate:]+suzuki_eligible[:rotate]
    targets=dict(counts)
    owned={n:sum(r['owner']==n for r in suzuki) for n in suzuki_eligible}
    for r in suzuki:
        n=min(order,key=lambda n:(targets[n],0 if owned[n]>targets[n]-counts[n] else 1));targets[n]+=1
    capacity={n:targets[n]-counts[n] for n in suzuki_eligible};remaining=[]
    for r in suzuki:
        if r['owner'] in capacity and capacity[r['owner']]>0:
            assignments[r['id']]=r['owner'];capacity[r['owner']]-=1
        else:remaining.append(r)
    for r in remaining:
        n=next(n for n in order if capacity[n]>0);assignments[r['id']]=n;capacity[n]-=1
    after={n:sum(v==n for v in assignments.values()) for n in agents}
    changes=[{'id':r['id'],'from':r['owner'],'to':assignments[r['id']],'modified':r['modified'],
              'reason':'Citroen coverage' if r['brand']=='Citroen' else 'Owner unavailable or opted out' if r['id'] in unavailable else 'Citroen-only role: move Suzuki' if r['id'] in specialization else 'New lead balance'} for r in rows if assignments[r['id']]!=r['owner']]
    return {'agents':[{'name':n,'eligible':n in eligible,'before':before[n],'after':after[n],
                       'protected':sum(r['id'] in locked and r['id'] not in released and r['owner']==assignments[r['id']]==n for r in rows),
                       'brand_role':'Citroen + Suzuki' if n==JAFFAR and config.get('jaffar_include_suzuki') else 'Citroen only' if n in reserved else 'Suzuki',
                       'suzuki':sum(r['brand']=='Suzuki' and assignments[r['id']]==n for r in rows),
                       'citroen':sum(r['brand']=='Citroen' and assignments[r['id']]==n for r in rows)} for n in agents],
            'changes':changes,'assignments':assignments,'unknown_brand':len(unknown),'total':len(rows),'citroen':len(citroen),
            'suzuki':sum(r['brand']=='Suzuki' for r in rows),'protected_count':sum(r['id'] in locked and r['id'] not in released and r['owner']==assignments[r['id']] for r in rows),
            'new_count':sum(r['id'] not in locked and r['brand'] in ('Suzuki','Citroen') for r in rows),
            'external_handoffs':sum(r['id'] in locked and r['owner']!=locked[r['id']]['owner'] for r in rows),
            'citroen_handler':handler,'cover_reason':cover_reason,'coverage_changes':coverage_changes,
            'brand_policy':BRAND_POLICY,'suzuki_eligible':suzuki_eligible,'specialization_changes':sum(c['id'] in specialization for c in changes),
            'availability_changes':sum(c['id'] in unavailable for c in changes),
            'empty_brand_as_suzuki':sum(r.get('brand_source') is None or r.get('brand_source') in ('','-None-') for r in rows),
            'held_citroen':0}


def prepare(root,payload,day,now=None,slot=None,unavailable=()):
    ctx=context(root,day,now,unavailable);rows=project(payload,root=root)
    if not ctx['ready']: raise ValueError('; '.join(ctx['reasons']))
    import rosters
    agents=rosters.qualifier_names(root)
    active={r['name'] for r in rosters.active_members(root,'qualifiers',day)}-set(unavailable)
    locked=allocation_locks(root);result=allocate(rows,ctx['eligible'],day,locked,settings(root),agents,root,archived=[n for n in agents if n not in active])
    result.update(date=day,slot=slot,context=ctx,rows=rows,state='preview',locks_digest=locks_digest(locked),as_of=(now or datetime.now(DUBAI)).isoformat())
    result['id']=hashlib.sha256(json.dumps([ctx['fingerprint'],slot,locks_digest(locked),rows,result['changes']],sort_keys=True).encode()).hexdigest()[:32]
    write(root,'preview.json',result)
    return public(result)


def public(plan):
    return {k:v for k,v in plan.items() if k not in ('rows','changes','results','assignments')} | {'changes_count':len(plan.get('changes',[])),
        'success_count':sum(r['success'] for r in plan.get('results',[])),'failed_count':sum(not r['success'] for r in plan.get('results',[]))}


def begin(root,plan_id,now=None,request_id=None,slot=None):
    now=now or datetime.now(DUBAI);day=now.date().isoformat()
    with LOCK:
        plan=read(root,'preview.json',{})
        if plan.get('id')!=plan_id or plan.get('date')!=day: raise ValueError('Refresh the current-day plan')
        if not 0<=(now-datetime.fromisoformat(plan['as_of'])).total_seconds()<=900:raise ValueError('Backlog plan is over 15 minutes old; collect a fresh complete snapshot')
        slot=slot or plan.get('slot')
        if not execution_allowed(root,day,now,request_id,slot): raise ValueError('Allocation is paused, outside its scheduled window or the manual request expired')
        ctx=context(root,day,now,plan['context'].get('zoho_unavailable',()))
        if not ctx['ready'] or ctx['fingerprint']!=plan['context']['fingerprint']: raise ValueError('Roster or supervisor settings changed; rebuild the plan')
        if plan.get('locks_digest')!=locks_digest(allocation_locks(root)):raise ValueError('A prior allocation completed; refresh the new-lead plan')
        if unresolved_audit(root):raise ValueError('A previous allocation needs owner audit before further writes')
        name=run_file(day,request_id,slot);run=read(root,name,{})
        if run: raise ValueError('Allocation already claimed for this date and slot; check its audit before any retry')
        if any(r.get('state')=='running' for r in all_runs(root)): raise ValueError('Another allocation is already running')
        plan.update(state='running',started_at=now.isoformat(),results=[],verified=False,request_id=request_id,
                    execution='manual' if request_id else 'scheduled',slot=slot,scheduled_time=settings(root)['time'])
        claim(root,name,plan)
        if request_id:
            job=read(root,request_file(request_id),{});job.update(state='running',started_at=now.isoformat(),message='Fetching and applying verified owner changes');write(root,request_file(request_id),job)
    return public(plan)


def batch(root,day,offset,payload,now=None,request_id=None,slot=None,allow_acknowledged=False):
    if type(offset) is not int or offset<0 or offset%100: raise ValueError('Invalid batch offset')
    now=now or datetime.now(DUBAI);run=read(root,run_file(day,request_id,slot),{})
    # The Zoho users skipped when the plan was built stay skipped for this run.
    ctx=context(root,day,now,run.get('context',{}).get('zoho_unavailable',()))
    if run.get('state')!='running' or not execution_allowed(root,day,now,request_id,slot) or (not request_id and run.get('scheduled_time')!=settings(root)['time']) or not ctx['ready'] or ctx['fingerprint']!=run['context']['fingerprint']:
        raise ValueError('Allocation paused, expired or roster changed; stop writes')
    changes=run['changes'][offset:offset+100]
    if not changes: raise ValueError('Batch is empty')
    acknowledged={r['id']:r for r in run['results']}
    if not allow_acknowledged and any(c['id'] in acknowledged for c in changes): raise ValueError('Batch already acknowledged; do not replay writes')
    fresh={r['id']:r for r in project(payload,root=root)};original={r['id']:r for r in run['rows']}
    # Must re-read each batch immediately before owner changes. Any latest edit,
    # status, brand or owner difference rejects the whole batch for review.
    pending=[r for r in changes if r['id'] not in acknowledged]
    settled=[r for r in changes if r['id'] in acknowledged]
    if (set(fresh)!={r['id'] for r in changes} or any(fresh[r['id']]!=original[r['id']] for r in pending)
            or any(not acknowledged[r['id']]['success'] or fresh[r['id']]['owner']!=r['to'] for r in settled)):
        raise ValueError('Backlog changed since planning; stop and record the partial run')
    owners=rules(root)['owner_ids']
    return {'path_variables':{'module':'Leads'},'body':{'data':[{'id':r['id'],'Owner':{'id':owners[r['to']]}} for r in pending],
                                                      'trigger':[],'skip_feature_execution':[{'name':'cadences'}]}}


def record_one(root,day,index,payload,request_id=None,slot=None):
    """Checkpoint each direct-API result before another owner PUT is attempted."""
    with LOCK:
        run=read(root,run_file(day,request_id,slot),{})
        if run.get('state')!='running' or type(index) is not int or index!=len(run['results']) or not 0<=index<len(run['changes']):
            raise ValueError('Owner result is out of order or was already acknowledged')
        rows=payload.get('data',[]) if isinstance(payload,dict) else []
        change=run['changes'][index]
        if len(rows)!=1 or rows[0].get('details',{}).get('id')!=change['id']:
            raise ValueError('Owner result is incomplete or uncertain; stop and audit')
        item=rows[0]
        run['results'].append({'id':change['id'],'from':change['from'],'to':change['to'],
            'success':item.get('status')=='success' and item.get('code')=='SUCCESS',
            'modified':item.get('details',{}).get('Modified_Time'),'code':item.get('code')})
        run.pop('inflight',None)
        write(root,run_file(day,request_id,slot),run)
    return public(run)


def record(root,day,offset,payload,request_id=None,slot=None):
    if type(offset) is not int or offset<0 or offset%100: raise ValueError('Invalid batch offset')
    with LOCK:
        run=read(root,run_file(day,request_id,slot),{})
        if run.get('state')!='running': raise ValueError('No running allocation')
        expected=run['changes'][offset:offset+100]
        rows=payload.get('data',[]) if isinstance(payload,dict) else []
        if len(rows)!=len(expected): raise ValueError('Incomplete update response; stop and audit the run')
        already={r['id'] for r in run['results']}
        for item,change in zip(rows,expected):
            if (item.get('details') or {}).get('id')!=change['id'] or change['id'] in already:
                raise ValueError('Update response ID mismatch or duplicate acknowledgment')
        for item,change in zip(rows,expected):
            run['results'].append({'id':change['id'],'from':change['from'],'to':change['to'],'success':item.get('status')=='success' and item.get('code')=='SUCCESS',
                                   'modified':(item.get('details') or {}).get('Modified_Time'),'code':item.get('code')})
        write(root,run_file(day,request_id,slot),run)
    return public(run)


def finish(root,day,payload=None,error=None,request_id=None,slot=None):
    with LOCK:
        run=read(root,run_file(day,request_id,slot),{})
        if run.get('state')!='running': raise ValueError('No running allocation')
        complete=len(run['results'])==len(run['changes']) and all(r['success'] for r in run['results'])
        if complete and payload is not None:
            fresh=project(payload,root=root);old={r['id']:r for r in run['rows']};expected={r['id']:r['to'] for r in run['changes']}
            by_id={r['id']:r for r in fresh}
            complete=set(expected)<=set(by_id) and all(by_id[ident]['owner']==owner for ident,owner in expected.items())
            if complete:run['assignments']={ident:by_id[ident]['owner'] for ident in old if ident in by_id and old[ident]['brand'] in ('Suzuki','Citroen')}
            run['verified']=complete
            if complete:
                latest={r['id']:r['modified'] for r in fresh}
                for result in run['results']:
                    if not result.get('modified'): result['modified']=latest[result['id']]
        else: complete=False
        run['state']='complete' if complete else ('partial' if any(r['success'] for r in run['results']) else 'failed')
        run['requires_audit']=not complete
        run['finished_at']=datetime.now(DUBAI).isoformat();run['message']='Owners verified after allocation' if complete else (error or 'Allocation incomplete; review Zoho owners before retrying')
        write(root,run_file(day,request_id,slot),run)
        if request_id:
            job=read(root,request_file(request_id),{});job.update(state=run['state'],finished_at=run['finished_at'],message=run['message'],
                changes_count=len(run['changes']),success_count=sum(r['success'] for r in run['results']));write(root,request_file(request_id),job)
    return public(run)


def audit(root,day,payload,request_id=None,slot=None):
    """Explicit supervisor review: reconcile a stopped run without writing CRM."""
    with LOCK:
        name=run_file(day,request_id,slot);run=read(root,name,{})
        if run.get('state') not in ('partial','failed') or 'rows' not in run:raise ValueError('No stopped allocation to audit')
        # Read-only review: leads may have left the backlog since planning (status or owner
        # changed by a person, converted or deleted). Read them as they are now.
        fresh={r['id']:r for r in project(payload,allow_external=True,root=root,require_filters=False)};changes=run.get('changes',[])
        missing=[c['id'] for c in changes if c['id'] not in fresh]
        # A lead missing from Zoho may only be skipped when Pulse provably never sent it an
        # owner change: the run stopped at its pre-write check and the lead has no result.
        stopped_before_write='Backlog changed since planning' in str(run.get('message',''))
        attempted={r['id'] for r in run.get('results',[])}
        if missing and (not stopped_before_write or set(missing)&attempted):
            raise ValueError('Audit requires the current owner of every attempted record, including excluded records')
        confirmed={c['id']:fresh[c['id']]['owner'] for c in changes if c['id'] in fresh and fresh[c['id']]['owner']==c['to']}
        acknowledged={r['id'] for r in run.get('results',[])}
        for result in run.get('results',[]):
            if result.get('success') and not result.get('modified') and result['id'] in confirmed:
                result['modified']=fresh[result['id']]['modified']
        for c in changes:
            if c['id'] in confirmed and c['id'] not in acknowledged:
                run['results'].append({'id':c['id'],'from':c['from'],'to':c['to'],'success':True,
                    'modified':fresh[c['id']]['modified'],'code':'AUDIT_CONFIRMED'})
        run.update(state='audited',assignments=confirmed,requires_audit=False,audited_at=datetime.now(DUBAI).isoformat(),
                   message='Stopped allocation reconciled after supervisor review: '+str(len(confirmed))+' of '+str(len(changes))+' planned owner change(s) are in place'+(' · '+str(len(missing))+' lead(s) no longer in Zoho Leads' if missing else '')+'. A new Distribute makes a fresh plan.')
        write(root,name,run)
        if request_id:
            job=read(root,request_file(request_id),{});job.update(state='audited',message=run['message']);write(root,request_file(request_id),job)
    return public(run)


def snapshot(root,day):
    supervisor.valid_day(day)
    runs=all_runs(root)
    preview=read(root,'preview.json',{})
    ctx=context(root,day,unavailable=preview.get('context',{}).get('zoho_unavailable',()) if preview.get('date')==day else ())
    locked=allocation_locks(root)
    if preview and preview.get('date')==day and (ctx['fingerprint']!=preview['context']['fingerprint'] or preview.get('locks_digest')!=locks_digest(locked)):
        if ctx['eligible'] and not ctx['unknown']:
            # Apply verified results to the cached display only. Execution always
            # collects a fresh live snapshot and never writes from this view.
            rows=[dict(r) for r in preview['rows']]
            newer={ident:owner for run in reversed(runs) if run.get('verified') and run.get('finished_at','')>=preview.get('as_of','')
                   for ident,owner in (run.get('assignments') or {c['id']:c['to'] for c in run.get('changes',[])}).items()}
            for r in rows:
                if r['id'] in newer:r['owner']=newer[r['id']]
            try:
                agents=__import__('rosters').qualifier_names(root)
                preview.update(allocate(rows,ctx['eligible'],day,locked,settings(root),agents,root),context=ctx,state='recalculated preview')
                preview['note']='Cached plan after verified allocations and availability edits; each run fetches a fresh live backlog.'
            except ValueError as error:
                preview['state']='stale';preview['note']=str(error)+'; this previous plan will not be applied.'
        else:
            preview['state']='stale';preview['note']='Availability is unresolved; this previous plan will not be applied.'
    return {'settings':settings(root),'context':ctx,'preview':({**public(preview),'agents':[a for a in preview.get('agents',[]) if a['name'] in {n['name'] for n in ctx['agents']}]}) if preview else None,
            'last_run':public(runs[0]) if runs else None,'requests':requests(root)[:10],'schedule_slots':schedule_slots(settings(root)),
            'roster':[r['name'] for r in __import__('rosters').active_members(root,'qualifiers',day) if r.get('zoho_user_id')],'protected_allocations':len(locked),
            'note':(JAFFAR or 'The Citroën specialist')+' and the active cover handle Citroen only. Suzuki and empty-Brand leads go to the other available, opted-in qualifiers. Prior Fair Play leads move away from unavailable owners; other protected allocations and later human handoffs stay fixed, except existing Citroen continuity and brand-role corrections. Fresh roster and complete backlog required.'}


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('action',choices=['query','context','prepare','begin','batch','record','finish','audit','snapshot','due','reported','fail-collection'])
    p.add_argument('--data',default=str(BASE.parent/'data'));p.add_argument('--date',default=datetime.now(DUBAI).date().isoformat());p.add_argument('--after');p.add_argument('--ids');p.add_argument('--plan');p.add_argument('--offset',type=int,default=0);p.add_argument('--error');p.add_argument('--file')
    p.add_argument('--request');p.add_argument('--slot');args=p.parse_args()
    def payload():
        return json.loads(Path(args.file).read_text(encoding='utf-8')) if args.file else json.load(sys.stdin)
    if args.action=='query': result={'query':query(args.after,args.ids.split(',') if args.ids else None)}
    elif args.action=='context': result=context(args.data,args.date)
    elif args.action=='prepare': result=prepare(args.data,payload(),args.date,slot=args.slot)
    elif args.action=='begin': result=begin(args.data,args.plan,request_id=args.request,slot=args.slot)
    elif args.action=='batch': result=batch(args.data,args.date,args.offset,payload(),request_id=args.request,slot=args.slot)
    elif args.action=='record': result=record(args.data,args.date,args.offset,payload(),request_id=args.request,slot=args.slot)
    elif args.action=='finish': result=finish(args.data,args.date,payload() if not args.error else None,args.error,request_id=args.request,slot=args.slot)
    elif args.action=='audit': result=audit(args.data,args.date,payload(),request_id=args.request,slot=args.slot)
    elif args.action=='due':result=due(args.data)
    elif args.action=='reported':result=reported(args.data,args.date)
    elif args.action=='fail-collection':result=fail_collection(args.data,args.date,args.error or 'Collection failed before allocation',args.request,args.slot)
    else: result=snapshot(args.data,args.date)
    print(json.dumps(result))
